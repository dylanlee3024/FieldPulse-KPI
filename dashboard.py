import streamlit as st
import pandas as pd
import altair as alt
import database
import sqlite3
import numpy as np

st.set_page_config(page_title="FieldPulse Metrics", layout="wide")

st.title("FieldPulse Service Professional Metrics")

# 5. Linking Logic (Dispatch -> Job)
def apply_invoice_linking(df_in, attribution_months):
    """
    Links 'Dispatch' invoices to 'Work' invoices.
    Rules:
    - Same Customer (cuid)
    - Dispatch Invoice: Total == 119 or 270
    - Work Invoice: Total > 0 (and not a dispatch fee)
    - Time Window: Work invoice is within N months * 30 days
    """
    # If attribution is disabled (0 months), return empty set
    if attribution_months == 0:
        return set(), [False]*len(df_in)

    df_in = df_in.sort_values(['customer_name', 'invoiced_date'])
    
    # We iterate by group to respect customer boundaries efficiently
    ids = df_in['id'].values
    names = df_in['customer_name'].values
    dates = df_in['invoiced_date'].values
    totals = df_in['total_amount'].values
    members = df_in['member_name'].values
    
    linked_indices = set()
    is_global_secondary = [False] * len(df_in)
    is_member_secondary = [False] * len(df_in)
    
    DISPATCH_FEES = [119.00, 270.00, 107.10]
    WINDOW_DAYS = attribution_months * 30
    
    for i in range(len(df_in)):
        # Must be a dispatch fee to start a chain
        if totals[i] in DISPATCH_FEES:
            current_name = names[i]
            current_date = dates[i]
            
            # Look ahead
            for j in range(i + 1, len(df_in)):
                if names[j] != current_name:
                    break
                
                # Check Time Window
                delta = pd.Timedelta(dates[j] - current_date).days
                if delta > WINDOW_DAYS:
                    break
                
                if delta < 0: continue
                    
                # Link if NOT a dispatch fee
                # Note: We consider any positive amount as "Work" if it's not a standard dispatch fee
                if totals[j] not in DISPATCH_FEES and totals[j] > 0:
                    linked_indices.add(i)
                    
                    # Global Stats: Always mark as secondary to avoid double counting opportunity
                    is_global_secondary[j] = True
                    
                    # Member Stats: Mark as secondary ONLY if it is the SAME person
                    # Logic: 
                    # - Same Person: Dispatcher gets Win (i), Worker gets 0 stats (j is secondary) => 1 Win total.
                    # - Different Person: Dispatcher gets Win (i), Worker (j) is NOT secondary => Worker gets Win (j). => 2 Wins total.
                    if members[i] == members[j]:
                        is_member_secondary[j] = True
                        
                    break
                    
    return linked_indices, is_global_secondary, is_member_secondary

# RE-LOAD Data to valid logic
@st.cache_data
def load_data_with_ids():
    conn = database.get_connection()
    query = '''
        SELECT 
            i.id,
            i.cuid,
            i.customer_name,
            i.invoiced_date, 
            i.total_amount, 
            i.amount_paid, 
            i.status, 
            a.member_name 
        FROM assignments a
        JOIN invoices i ON a.invoice_id = i.id
        ORDER BY i.invoiced_date ASC
    '''
    df = pd.read_sql_query(query, conn)
    conn.close()
    
    df['invoiced_date'] = pd.to_datetime(df['invoiced_date'])
    df['week_start'] = df['invoiced_date'].dt.to_period('W-SUN').apply(lambda r: r.start_time)
    
    ALLOWED_PREFIXES = ["Aiden", "Adriana", "Quinn", "Chris", "Carter"]
    df = df[df['member_name'].apply(lambda x: any(x.startswith(p) for p in ALLOWED_PREFIXES))]
    
    return df

df = load_data_with_ids()

if df.empty:
    st.warning("No data found in database. Run sync_invoices.py first.")
    st.stop()

# --- CONTROLS ---
st.sidebar.header("Configuration")

# 1. Attribution Window
attribution_months = st.sidebar.select_slider(
    "Attribution Window (Months)",
    options=[0, 1, 2, 3, 4],
    value=2,
    help="How many months after a dispatch fee can a job count as linked?"
)

# 2. Include $0 Invoices
include_zeros = st.sidebar.checkbox(
    "Include $0 Invoices", 
    value=False,
    help="If checked, $0 invoices count as Opportunities (Losses)."
)

# 3. Paid Status Filter
# User wants to toggle conversion based on paid status (paid, unpaid, partially paid)
# FieldPulse Status: 4=Paid, 3=Sent (Unpaid), others?
# We define "Partially Paid" as status!=4 but amount_paid > 0.
# We define "Unpaid" as status!=4 and amount_paid == 0 (and total > 0).

status_options = ["Paid", "Partially Paid", "Unpaid"]
selected_statuses = st.sidebar.multiselect(
    "Count as Conversion if...",
    options=status_options,
    default=["Paid", "Partially Paid"],
    help="Select which invoice states count as a successful conversion."
)

# --- APPLY LOGIC ---
df = df.sort_values(['customer_name', 'invoiced_date']).reset_index(drop=True)

# 1. Zero Filter
if not include_zeros:
    df = df[df['total_amount'] > 0].reset_index(drop=True)

# 2. Apply Linking (Dynamic)
# 2. Apply Linking (Dynamic)
linked_indices, is_global_secondary, is_member_secondary = apply_invoice_linking(df, attribution_months)

df['is_linked_converted'] = False
if linked_indices:
    df.loc[list(linked_indices), 'is_linked_converted'] = True

df['is_secondary'] = is_global_secondary
df['is_member_secondary'] = is_member_secondary

# 3. Conversion Status Logic
DISPATCH_FEES = [119.00, 270.00, 107.10]

# Define "Paid Categories" for each row
def get_payment_category(row):
    # Logic:
    # Paid: Status 4 OR (Total > 0 and Paid >= Total)
    # Partially Paid: Paid > 0 but < Total
    # Unpaid: Paid == 0
    
    # FP Status 4 seems to be explicit "Paid".
    if row['status'] == 4:
        return "Paid"
    
    if row['amount_paid'] >= row['total_amount'] and row['total_amount'] > 0:
        return "Paid"
        
    if row['amount_paid'] > 0.01:
        return "Partially Paid"
        
    return "Unpaid"

# Vectorized Approach for speed
conditions = [
    (df['status'] == 4) | ((df['amount_paid'] >= df['total_amount']) & (df['total_amount'] > 0)),
    (df['amount_paid'] > 0.01)
]
choices = ["Paid", "Partially Paid"]
df['payment_category'] = np.select(conditions, choices, default="Unpaid")

# Metric: Is this invoice "Accepted/Won" based on user selection?
df['is_accepted_status'] = df['payment_category'].isin(selected_statuses)

# Breakdown Flags for Tooltip
# 1. Dispatch Fees (Standalone): Is Dispatch AND NOT Linked
# Need to check row-by-row or vectorized?
# 'is_linked_converted' is True if it's the WINNER dispatch fee.
# 'is_secondary' is True if it's the Job linked to it.
# 'Standalone' here means a Dispatch Fee that did NOT convert.
df['is_dispatch_standalone'] = df['total_amount'].isin(DISPATCH_FEES) & (~df['is_linked_converted'])

# 2. $0 Visits: Total == 0
df['is_zero_visit'] = df['total_amount'] == 0

# 3. Linked Estimates: Is Linked Converted
# Note: This flag exists: 'is_linked_converted'

# 4. Payment Buckets
df['is_cat_paid'] = df['payment_category'] == "Paid"
df['is_cat_partial'] = df['payment_category'] == "Partially Paid"
df['is_cat_unpaid'] = df['payment_category'] == "Unpaid"

# 5. Total Invoices (Raw Count)
df['is_raw_invoice'] = True


# Standard Conversion:
# 1. Must be "Accepted" (Paid/Partial/Unpaid based on toggle)
# 2. Must NOT be a Dispatch Fee (that's an opportunity)
# 3. Must NOT be Secondary (that's attributed to the dispatch)
# 4. CRITICAL FIX: Must have value > 0 to be a "Standard" conversion. 
#    A $0 invoice is an Opportunity (Loss) if included, but rarely a Win (Revenue=0).
is_standard_conversion = (
    df['is_accepted_status'] & 
    (~df['total_amount'].isin(DISPATCH_FEES)) & 
    (~df['is_secondary']) & 
    (df['total_amount'] > 0) 
)

df['is_converted'] = is_standard_conversion | df['is_linked_converted']

# Opportunity Definition (Global)
df['is_opportunity'] = df['total_amount'].isin(DISPATCH_FEES) | ((~df['total_amount'].isin(DISPATCH_FEES)) & (~df['is_secondary']))

# MEMBER STATS: Hybrid Logic
# Opportunity: 
# - Dispatch Fee: Always 1 Opp.
# - Work Invoice: 1 Opp IF not Member Secondary (Same Person). 
#   If Different Person, is_member_secondary is False, so they get 1 Opp. Correct.
df['is_member_opportunity'] = df['total_amount'].isin(DISPATCH_FEES) | ((~df['total_amount'].isin(DISPATCH_FEES)) & (~df['is_member_secondary']))

# Member Conversion
# 1. Dispatch -> Win (if Linked)
# 2. Work -> Win (if Standalone for that Member) which means NOT Member Secondary AND Accepted AND > 0
cond_dispatch_win = df['total_amount'].isin(DISPATCH_FEES) & df['is_linked_converted']
cond_work_win = (~df['total_amount'].isin(DISPATCH_FEES)) & df['is_accepted_status'] & (df['total_amount'] > 0) & (~df['is_member_secondary'])

df['is_member_converted'] = cond_dispatch_win | cond_work_win

# 3. Controls
st.markdown("### Controls")
col_c1, col_c2, col_c3 = st.columns([1, 1, 2])

with col_c1:
    view_mode = st.radio("View Frequency", ["Daily", "Weekly", "Bi-Weekly", "Monthly"], horizontal=True, index=1)

with col_c2:
    use_rolling = st.checkbox("Smooth Data (Rolling Avg)", value=True)
    if view_mode == "Daily":
        rolling_window = 7
    elif view_mode == "Weekly":
        rolling_window = 4
    elif view_mode == "Bi-Weekly":
        rolling_window = 3
    else: # Monthly
        rolling_window = 3

# 4. Grouping Logic
if view_mode == "Weekly":
    df['period_start'] = df['invoiced_date'].dt.to_period('W-SUN').apply(lambda r: r.start_time)
elif view_mode == "Bi-Weekly":
    ref_date = pd.Timestamp("2024-12-30") 
    days_diff = (df['invoiced_date'] - ref_date).dt.days
    df['period_start'] = ref_date + pd.to_timedelta((days_diff // 14) * 14, unit='D')
elif view_mode == "Monthly":
    df['period_start'] = df['invoiced_date'].dt.to_period('M').apply(lambda r: r.start_time)
else: # Daily
    df['period_start'] = df['invoiced_date'].dt.floor('D')

all_periods = sorted(df['period_start'].unique())

with col_c3:
    if len(all_periods) > 1:
        start, end = st.select_slider(
            "Select Date Range",
            options=all_periods,
            value=(all_periods[0], all_periods[-1])
        )
    else:
        start, end = all_periods[0], all_periods[0]

# 5. Aggregation
# Member Stats: Use MEMBER Flags (Credit both Opener and Closer)
member_stats = df.groupby(['member_name', 'period_start']).agg(
    total_inv=('is_member_opportunity', 'sum'), 
    conv_inv=('is_member_converted', 'sum'),
    revenue=('amount_paid', 'sum')
).reset_index()
member_stats['conversion_rate'] = (member_stats['conv_inv'] / member_stats['total_inv']) * 100

# Global Stats: Use GLOBAL Flags (Avoid Double Counting)
global_stats = df.groupby(['period_start']).agg(
    total_inv=('is_opportunity', 'sum'),
    conv_inv=('is_converted', 'sum'),
    revenue=('amount_paid', 'sum')
).reset_index()
global_stats['member_name'] = 'Campbells Average'
global_stats['conversion_rate'] = (global_stats['conv_inv'] / global_stats['total_inv']) * 100

# 6. Smoothing & Filtering
def process_stats(stats_df):
    stats_df = stats_df.sort_values(['member_name', 'period_start'])
    
    if use_rolling:
        stats_df['conversion_rate'] = stats_df.groupby('member_name')['conversion_rate'].transform(lambda x: x.rolling(window=rolling_window, min_periods=1).mean())
        stats_df['revenue'] = stats_df.groupby('member_name')['revenue'].transform(lambda x: x.rolling(window=rolling_window, min_periods=1).mean())
        
    return stats_df[
        (stats_df['period_start'] >= start) & 
        (stats_df['period_start'] <= end)
    ]

final_member_stats = process_stats(member_stats)
final_global_stats = process_stats(global_stats)

# 7. Visualization
# --- 7. Visualization ---
# Color Scheme
# We define a consistent mapping for known people + Average
COLOR_DOMAIN = ["Aiden C.", "Adriana P.", "Quinn N.", "Chris C.", "Carter S.", "Campbells Average"] 
# Note: Ensure these names match the 'member_name' in DB exactly or they will be gray/default.
# The DB names are typically "First Initial." format. 
# We should probably fetch distinct names or map loosely. 
# For safety, let's use the exact names seen in report or just rely on Altair to color distinct strings if we don't strict limit.
# BUT User asked for "same color throughout".
# Let's try to map the top 10 names dynamically or strict map the whitelisted ones.
# Whitelist: ["Aiden", "Adriana", "Quinn", "Chris", "Carter"]
# The DB seems to return "Quinn N." etc. from previous outputs.
COLOR_SCALE = alt.Scale(scheme='category10') # Use a scheme, but we need consistency.

def build_chart(title, metric, y_axis_title, format_type):
    selection = alt.selection_point(fields=['member_name'], bind='legend')
    
    # Base: Member Lines
    member_line = alt.Chart(final_member_stats).mark_line(point=True).encode(
        x=alt.X('period_start:T', title='Date', axis=alt.Axis(format='%Y-%m-%d')),
        y=alt.Y(f'{metric}:Q', title=y_axis_title),
        # Use member_name for color to keep it consistent if we use same data source
        color=alt.Color('member_name', title='Professional', scale=COLOR_SCALE),
        opacity=alt.condition(selection, alt.value(1), alt.value(0.1)),
        tooltip=[
            alt.Tooltip('period_start', title='Date', format='%Y-%m-%d'),
            'member_name', 
            alt.Tooltip(metric, format=format_type), 
            'total_inv'
        ]
    ).add_params(selection)

    # Layer: Company Average (Yellow Dotted, thicker)
    avg_line = alt.Chart(final_global_stats).mark_line(strokeDash=[5, 5], color='#FFD700', strokeWidth=4).encode(
        x=alt.X('period_start:T', axis=alt.Axis(format='%Y-%m-%d')),
        y=f'{metric}:Q',
        tooltip=[
            alt.Tooltip('period_start', title='Date', format='%Y-%m-%d'),
            alt.Tooltip('member_name', title='Metric'), 
            alt.Tooltip(metric, format=format_type)
        ]
    )

    return (member_line + avg_line).properties(
        title=title,
        height=400
    ).interactive()

st.subheader("Conversion Rate (%)")
st.altair_chart(build_chart("Conversion Rate Over Time", "conversion_rate", "Rate (%)", ".1f"), use_container_width=True)

st.subheader("Revenue ($)")
st.altair_chart(build_chart("Revenue Over Time", "revenue", "Revenue ($)", "$,.2f"), use_container_width=True)

st.markdown("### Raw Data")
st.dataframe(final_member_stats.sort_values(['period_start', 'member_name']))


# --- 8. Last Month Bar Chart ---
st.markdown("---")
st.subheader("Previous Month Conversion Summary")

# Calculate Last Month Range
today = pd.Timestamp.now()
first_of_month = today.replace(day=1)
last_month_end = first_of_month - pd.Timedelta(days=1)
last_month_start = last_month_end.replace(day=1)

start_str = last_month_start.strftime('%Y-%m-%d')
end_str = last_month_end.strftime('%Y-%m-%d')
month_name = last_month_start.strftime('%B %Y')

st.write(f"**Period:** {month_name} ({start_str} to {end_str})")

# Filter DF for Last Month
last_month_df = df[
    (df['invoiced_date'] >= last_month_start) & 
    (df['invoiced_date'] <= last_month_end)
]

# --- HELPER: Build Bar Chart Data ---
def build_aggregated_bar_chart(df_slice, title):
    if df_slice.empty:
        st.info(f"No data found for {title}.")
        return None

    # Aggregate by Member with DETAILED Breakdown
    lm_stats = df_slice.groupby('member_name').agg(
        total_inv=('is_member_opportunity', 'sum'),
        conv_inv=('is_member_converted', 'sum'),
        revenue=('amount_paid', 'sum'),
        # Breakdown Metrics
        count_dispatch=('is_dispatch_standalone', 'sum'),
        count_zero=('is_zero_visit', 'sum'),
        count_linked=('is_linked_converted', 'sum'),
        count_paid=('is_cat_paid', 'sum'),
        count_partial=('is_cat_partial', 'sum'),
        count_unpaid=('is_cat_unpaid', 'sum'),
        count_raw_total=('is_raw_invoice', 'sum')
    ).reset_index()
    lm_stats['conversion_rate'] = (lm_stats['conv_inv'] / lm_stats['total_inv']) * 100
    
    # NEW METRICS
    # Avg Sale = Revenue / Converted
    lm_stats['avg_sale'] = lm_stats.apply(lambda x: x['revenue'] / x['conv_inv'] if x['conv_inv'] > 0 else 0, axis=1)
    
    # Revenue Per Lead = Revenue / Total Invoices (Opportunities)
    lm_stats['rev_per_lead'] = lm_stats.apply(lambda x: x['revenue'] / x['total_inv'] if x['total_inv'] > 0 else 0, axis=1)
    
    # Global Avg for Slice (Using STRICT Global Logic)
    global_slice_agg = df_slice.agg({
        'is_opportunity': 'sum', # Strict
        'is_converted': 'sum',   # Strict
        'amount_paid': 'sum',
        'is_dispatch_standalone': 'sum',
        'is_zero_visit': 'sum',
        'is_linked_converted': 'sum',
        'is_cat_paid': 'sum',
        'is_cat_partial': 'sum',
        'is_cat_unpaid': 'sum',
        'is_raw_invoice': 'sum'
    })
    
    total_i = global_slice_agg['is_opportunity']
    total_c = global_slice_agg['is_converted']
    total_r = global_slice_agg['amount_paid']
    global_rate = (total_c / total_i * 100) if total_i > 0 else 0
    
    # Global New Metrics
    global_avg_sale = (total_r / total_c) if total_c > 0 else 0
    global_rev_per_lead = (total_r / total_i) if total_i > 0 else 0
    
    # Avg Revenue Per Rep (Estimation for context)
    avg_rev = total_r / len(lm_stats) if len(lm_stats) > 0 else 0
    
    # Create a row for Average
    avg_row = pd.DataFrame([{
        'member_name': 'Company Average', 
        'conversion_rate': global_rate,
        'revenue': avg_rev, 
        'avg_sale': global_avg_sale,
        'rev_per_lead': global_rev_per_lead,
        
        'total_inv': total_i,
        'conv_inv': total_c,
        'count_dispatch': global_slice_agg['is_dispatch_standalone'],
        'count_zero': global_slice_agg['is_zero_visit'],
        'count_linked': global_slice_agg['is_linked_converted'],
        'count_paid': global_slice_agg['is_cat_paid'],
        'count_partial': global_slice_agg['is_cat_partial'],
        'count_unpaid': global_slice_agg['is_cat_unpaid'],
        'count_raw_total': global_slice_agg['is_raw_invoice']
    }])
    
    # Combine
    plot_data = pd.concat([lm_stats, avg_row])
    
    # Text Formatting: Stack Rate and Revenue
    plot_data['label_text'] = plot_data.apply(lambda x: f"{x['conversion_rate']:.1f}%\n${x['revenue']:,.0f}", axis=1)

    # Chart
    bar_chart = alt.Chart(plot_data).mark_bar().encode(
        x=alt.X('member_name', sort='-y', title='Professional', axis=alt.Axis(labelAngle=0)),
        y=alt.Y('conversion_rate', title='Conversion Rate (%)'),
        color=alt.Color('member_name', legend=None, scale=COLOR_SCALE),
        tooltip=[
            'member_name', 
            alt.Tooltip('conversion_rate', format='.1f', title="Conversion Rate"),
            alt.Tooltip('revenue', format='$,.2f', title="Revenue"),
            alt.Tooltip('avg_sale', format='$,.2f', title="Average Sale"),
            alt.Tooltip('rev_per_lead', format='$,.2f', title="Revenue Per Lead"),
            alt.Tooltip('total_inv', title="Total Opportunities"),
            alt.Tooltip('count_dispatch', title="Unlinked Dispatch Fees"),
            alt.Tooltip('count_zero', title="$0 Visits"),
            alt.Tooltip('count_linked', title="Linked Estimates"),
            alt.Tooltip('count_paid', title="Paid Invoices"),
            alt.Tooltip('count_partial', title="Partially Paid"),
            alt.Tooltip('count_unpaid', title="Unpaid Invoices"),
            alt.Tooltip('count_raw_total', title="Total Raw Invoices")
        ]
    ).properties(
        title=title,
        height=500 
    )
    
    # Add text labels on bars
    text = bar_chart.mark_text(
        align='center',
        baseline='bottom',
        dy=-5,
        lineBreak='\n' 
    ).encode(
        text='label_text'
    )
    
    return bar_chart + text


# --- 8. Last Month Bar Chart ---
st.markdown("---")
st.subheader("Previous Month Conversion Summary")

# Calculate Last Month Range
today = pd.Timestamp.now()
first_of_month = today.replace(day=1)
last_month_end = first_of_month - pd.Timedelta(days=1)
last_month_start = last_month_end.replace(day=1)

start_str = last_month_start.strftime('%Y-%m-%d')
end_str = last_month_end.strftime('%Y-%m-%d')
month_name = last_month_start.strftime('%B %Y')

st.write(f"**Period:** {month_name} ({start_str} to {end_str})")

# Filter DF for Last Month
last_month_df = df[
    (df['invoiced_date'] >= last_month_start) & 
    (df['invoiced_date'] <= last_month_end)
]

chart = build_aggregated_bar_chart(last_month_df, f"Conversion Rate - {month_name}")
if chart:
    st.altair_chart(chart, use_container_width=True)


# --- 9. Custom Date Range Analysis ---
st.markdown("---")
st.subheader("Custom Date Range Analysis")
st.write("Select a specific date range to analyze metrics.")

col_d1, col_d2 = st.columns(2)
with col_d1:
    custom_start = st.date_input("Start Date", value=last_month_start)
with col_d2:
    custom_end = st.date_input("End Date", value=last_month_end)

if custom_start > custom_end:
    st.error("Error: End Date must be after Start Date.")
else:
    # Filter
    # Convert date to datetime for comparison
    c_start_dt = pd.Timestamp(custom_start)
    c_end_dt = pd.Timestamp(custom_end) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1) # End of day
    
    custom_df = df[
        (df['invoiced_date'] >= c_start_dt) & 
        (df['invoiced_date'] <= c_end_dt)
    ]
    
    st.write(f"**Analyzing:** {custom_start} to {custom_end} ({len(custom_df)} invoices)")
    
    custom_chart = build_aggregated_bar_chart(custom_df, f"Conversion Rate ({custom_start} - {custom_end})")
    if custom_chart:
        st.altair_chart(custom_chart, use_container_width=True)


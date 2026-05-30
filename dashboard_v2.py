"""
FieldPulse Service Professional Metrics Dashboard v2
Work-order-first approach with coachable conversion tracking.
"""
import streamlit as st
import pandas as pd
import altair as alt
import database_v2 as db
import calculate_metrics_v2 as metrics
import json
from datetime import datetime, timedelta

st.set_page_config(page_title="FieldPulse Metrics v2", layout="wide")

st.title("FieldPulse Service Professional Metrics")
st.caption("Work Order-Based Conversion Tracking")

# ================================
# SIDEBAR CONTROLS
# ================================
st.sidebar.header("Configuration")

# Attribution Window
attribution_months = st.sidebar.select_slider(
    "Attribution Window (Months)",
    options=[1, 2, 3, 6, 12],
    value=3,
    help="How far back to look for dispatch-to-work linkage"
)

# Zero Invoice Toggles
include_no_invoice = st.sidebar.checkbox(
    "Include WOs with No Invoice", 
    value=True,
    help="Count work orders that have NO linked invoice as opportunities"
)

include_zero_invoice = st.sidebar.checkbox(
    "Include WOs with $0 Invoice", 
    value=True,
    help="Count work orders with a linked invoice totaling $0 as opportunities"
)

# Paid Status Filter (what counts as a conversion)
status_options = ["Paid", "Partially Paid", "Unpaid"]
selected_statuses = st.sidebar.multiselect(
    "Count as Conversion if...",
    options=status_options,
    default=["Paid", "Partially Paid"],
    help="Select which invoice payment states count as a successful conversion."
)

# Team Member Filter
st.sidebar.markdown("---")
st.sidebar.subheader("Team Members")

# Detailed Export
# (Moved to after data load)


# ================================
# LOAD DATA
# ================================
@st.cache_data(ttl=60)
def load_work_orders():
    """Load work orders with metrics."""
    return metrics.get_work_orders_with_metrics()

@st.cache_data(ttl=60)
def load_member_acceptance_rates():
    """Load member acceptance rates."""
    return db.get_all_member_stats()

work_orders = load_work_orders()

if not work_orders:
    st.warning("No data found in database. Run `python3 sync_work_orders.py` first.")
    st.stop()

# Get metrics dataframe rows
metric_rows = metrics.get_metrics_dataframe(
    include_no_invoice=include_no_invoice,
    include_zero_invoice=include_zero_invoice,
    attribution_months=attribution_months,
    conversion_payment_statuses=selected_statuses
)

if not metric_rows:
    st.warning("No metric data available with current filters.")
    st.stop()

df = pd.DataFrame(metric_rows)

# Parse dates
df['created_at'] = pd.to_datetime(df['created_at'], errors='coerce')
df = df.dropna(subset=['created_at'])

# Filter to tracked professionals only (by first name prefix)
TRACKED_PROFESSIONALS = ["Adriana", "Aiden", "Quinn", "Chris", "Carter"]
df = df[df['member_name'].apply(lambda x: any(x.startswith(p) for p in TRACKED_PROFESSIONALS))]

# Add payment status classification
DISPATCH_FEES = [119.00, 270.00, 107.10]

def get_payment_category(row):
    """Classify payment status."""
    total = row['total_amount'] or 0
    paid = row['amount_paid'] or 0
    if paid >= total and total > 0:
        return "Paid"
    if paid > 0.01:
        return "Partially Paid"
    return "Unpaid"

df['payment_category'] = df.apply(get_payment_category, axis=1)
# Note: is_conversion is now calculated in metrics based on the status

# Add classification flags for tooltips
df['is_dispatch_fee'] = df['total_amount'].apply(lambda x: x in DISPATCH_FEES if x else False)
df['is_zero_invoice'] = df['total_amount'] == 0

# Get unique members
all_members = sorted(df['member_name'].unique().tolist())

# Member filter
selected_members = st.sidebar.multiselect(
    "Filter Members",
    options=all_members,
    default=all_members,
    help="Select which team members to show"
)

if selected_members:
    df = df[df['member_name'].isin(selected_members)]

# Detailed Export (Sidebar)
st.sidebar.markdown("---")
st.sidebar.download_button(
    label="Download Detailed CSV",
    data=df.to_csv(index=False).encode('utf-8'),
    file_name=f"fieldpulse_metrics_export_{datetime.now().strftime('%Y-%m-%d')}.csv",
    mime='text/csv',
    help="Download full dataset with linking details for verification"
)

# ================================
# CALCULATE METRICS
# ================================
member_metrics = metrics.calculate_member_metrics(
    work_orders, 
    include_no_invoice=include_no_invoice,
    include_zero_invoice=include_zero_invoice,
    attribution_months=attribution_months,
    conversion_payment_statuses=selected_statuses
)

# Filter to selected members
member_metrics = {k: v for k, v in member_metrics.items() if k in selected_members}

# ================================
# AGGREGATE BY PERIOD
# ================================
st.markdown("### View Controls")
col_c1, col_c2, col_c3 = st.columns([1, 1, 2])

with col_c1:
    view_mode = st.radio("View Frequency", ["Daily", "Weekly", "Bi-Weekly", "Monthly"], horizontal=True, index=1)

with col_c2:
    use_rolling = st.checkbox("Smooth Data (Rolling Avg)", value=True)
    if view_mode == "Daily":
        rolling_window = 7
    elif view_mode == "Weekly":
        rolling_window = 4
    else:
        rolling_window = 2

# Period grouping
def get_period_start(date, mode):
    if mode == "Daily":
        return date.date()
    elif mode == "Weekly":
        return date.date() - timedelta(days=date.weekday())
    elif mode == "Bi-Weekly":
        week = date.isocalendar()[1]
        biweek = (week - 1) // 2
        year = date.year
        first_day = datetime(year, 1, 1).date()
        days_to_monday = (7 - first_day.weekday()) % 7
        first_monday = first_day + timedelta(days=days_to_monday)
        if first_day.weekday() == 0:
            first_monday = first_day
        return first_monday + timedelta(weeks=biweek * 2)
    else:  # Monthly
        return date.replace(day=1).date()

df['period_start'] = df['created_at'].apply(lambda x: get_period_start(x, view_mode))

# Conversion status is now calculated precisely in calculate_metrics_v2
# df already has 'is_conversion' column with accurate linking logic
df['is_opportunity'] = 1

# Aggregate by member and period
member_stats = df.groupby(['member_name', 'period_start']).agg(
    total_inv=('is_opportunity', 'sum'),
    conv_inv=('is_conversion', 'sum'),
    revenue=('amount_paid', 'sum')
).reset_index()

member_stats['conversion_rate'] = (member_stats['conv_inv'] / member_stats['total_inv']) * 100
member_stats['conversion_rate'] = member_stats['conversion_rate'].fillna(0)

# Global stats (company average)
global_stats = df.groupby('period_start').agg(
    total_inv=('is_opportunity', 'sum'),
    conv_inv=('is_conversion', 'sum'),
    revenue=('amount_paid', 'sum')
).reset_index()
global_stats['member_name'] = "Campbells Average"
global_stats['conversion_rate'] = (global_stats['conv_inv'] / global_stats['total_inv']) * 100

# Date range filter
st.markdown("---")
all_periods = sorted(df['period_start'].unique())

if len(all_periods) > 1:
    with col_c3:
        start, end = st.select_slider(
            "Date Range",
            options=all_periods,
            value=(all_periods[0], all_periods[-1])
        )
else:
    start, end = all_periods[0], all_periods[0]

# Apply smoothing
def process_stats(stats_df):
    stats_df = stats_df[(stats_df['period_start'] >= start) & (stats_df['period_start'] <= end)]
    if use_rolling and len(stats_df) > rolling_window:
        stats_df = stats_df.sort_values('period_start')
        stats_df['conversion_rate'] = stats_df.groupby('member_name')['conversion_rate'].transform(
            lambda x: x.rolling(window=rolling_window, min_periods=1).mean()
        )
    return stats_df

final_member_stats = process_stats(member_stats.copy())
final_global_stats = process_stats(global_stats.copy())

# Combine for charting
chart_data = pd.concat([final_member_stats, final_global_stats], ignore_index=True)
chart_data['period_start'] = pd.to_datetime(chart_data['period_start'])

# ================================
# CHARTS
# ================================

# Color scheme
COLOR_SCALE = alt.Scale(scheme='category10')

def build_chart(title, metric, y_axis_title, format_type):
    base = alt.Chart(chart_data).encode(
        x=alt.X('period_start:T', title='Date'),
        y=alt.Y(f'{metric}:Q', title=y_axis_title),
        color=alt.Color('member_name:N', scale=COLOR_SCALE, title='Team Member'),
        strokeDash=alt.condition(
            alt.datum.member_name == 'Campbells Average',
            alt.value([5, 5]),
            alt.value([0])
        ),
        tooltip=[
            alt.Tooltip('member_name:N', title='Member'),
            alt.Tooltip('period_start:T', title='Date'),
            alt.Tooltip(f'{metric}:Q', title=y_axis_title, format=format_type)
        ]
    )
    
    line = base.mark_line(point=True)
    
    return line.properties(title=title, height=400).interactive()

st.subheader("Conversion Rate (%)")
st.altair_chart(build_chart("Conversion Rate Over Time", "conversion_rate", "Rate (%)", ".1f"), use_container_width=True)

st.subheader("Revenue ($)")
st.altair_chart(build_chart("Revenue Over Time", "revenue", "Revenue ($)", ",.0f"), use_container_width=True)

# ================================
# SUMMARY STATS TABLE
# ================================
st.markdown("---")
st.subheader("Summary by Team Member")

summary_data = []
for member_name, m in member_metrics.items():
    summary_data.append({
        'Member': member_name,
        'Opportunities': m['opportunities'],
        'Conversions': m['conversions'],
        'Pending Credit': f"{m['pending_credit']:.1f}",
        'Conversion Rate': f"{m['conversion_rate']:.1f}%",
        'Revenue': f"${m['revenue']:,.2f}"
    })

if summary_data:
    summary_df = pd.DataFrame(summary_data)
    summary_df = summary_df.sort_values('Conversion Rate', ascending=False)
    st.dataframe(summary_df, use_container_width=True, hide_index=True)

# ================================
# ESTIMATE ACCEPTANCE RATES
# ================================
st.markdown("---")
st.subheader("Estimate Acceptance Rates (6-Month Rolling)")

acceptance_rates = load_member_acceptance_rates()

if acceptance_rates:
    acceptance_df = pd.DataFrame(acceptance_rates)
    acceptance_df = acceptance_df[acceptance_df['member_name'].isin(selected_members)]
    
    if not acceptance_df.empty:
        acceptance_df['acceptance_rate_pct'] = acceptance_df['acceptance_rate'] * 100
        acceptance_df = acceptance_df.rename(columns={
            'member_name': 'Member',
            'total_estimates': 'Total Estimates',
            'accepted_estimates': 'Accepted',
            'acceptance_rate_pct': 'Acceptance Rate (%)'
        })
        acceptance_df = acceptance_df[['Member', 'Total Estimates', 'Accepted', 'Acceptance Rate (%)']]
        acceptance_df['Acceptance Rate (%)'] = acceptance_df['Acceptance Rate (%)'].apply(lambda x: f"{x:.1f}%")
        acceptance_df = acceptance_df.sort_values('Acceptance Rate (%)', ascending=False)
        st.dataframe(acceptance_df, use_container_width=True, hide_index=True)
    else:
        st.info("No estimate acceptance data for selected members.")
else:
    st.info("No estimate acceptance data available. Run a full sync to calculate rates.")

# ================================
# PREVIOUS MONTH BAR CHART
# ================================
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

# Filter for Last Month
last_month_df = df[
    (df['created_at'] >= last_month_start) & 
    (df['created_at'] <= last_month_end)
]

def build_bar_chart(df_slice, title):
    """Build a bar chart showing conversion rates by member with full validation metrics."""
    if df_slice.empty:
        st.info(f"No data found for {title}.")
        return None, None
    
    DISPATCH_FEES = [119.00, 270.00, 107.10]
    
    # Aggregate by Member with all validation fields
    bar_stats = df_slice.groupby('member_name').agg(
        total_work_orders=('work_order_id', 'nunique'),
        total_invoices=('is_opportunity', 'sum'),
        total_revenue=('amount_paid', 'sum'),
        dispatch_fees_only=('is_dispatch_fee', 'sum'),
        converted_dispatches=('is_dispatch_fee', lambda x: ((x) & (df_slice.loc[x.index, 'is_conversion'] == 1)).sum()),
        unconverted_dispatches=('is_dispatch_fee', lambda x: ((x) & (df_slice.loc[x.index, 'is_conversion'] == 0)).sum()),
        dispatch_with_estimate=('has_estimate', 'sum'),
        zero_invoices=('is_zero_invoice', 'sum'),
        paid_invoices=('payment_category', lambda x: (x == 'Paid').sum()),
        partial_paid=('payment_category', lambda x: (x == 'Partially Paid').sum()),
        unpaid_invoices=('payment_category', lambda x: (x == 'Unpaid').sum()),
        conv_inv=('is_conversion', 'sum')
    ).reset_index()
    
    bar_stats['conversion_rate'] = (bar_stats['conv_inv'] / bar_stats['total_invoices']) * 100
    bar_stats['avg_sale'] = bar_stats.apply(lambda x: x['total_revenue'] / x['conv_inv'] if x['conv_inv'] > 0 else 0, axis=1)
    bar_stats['rev_per_lead'] = bar_stats.apply(lambda x: x['total_revenue'] / x['total_invoices'] if x['total_invoices'] > 0 else 0, axis=1)
    
    # Merge Acceptance Rate
    acceptance_rates = load_member_acceptance_rates()
    acc_map = {m['member_name']: m['acceptance_rate'] * 100 for m in acceptance_rates}
    
    # Add to bar_stats
    bar_stats['acceptance_rate'] = bar_stats['member_name'].map(acc_map).fillna(0)
    
    # Company Average (aggregate all)
    total_wo = df_slice['work_order_id'].nunique()
    total_inv = df_slice['is_opportunity'].sum()
    total_rev = df_slice['amount_paid'].sum()
    total_disp = df_slice['is_dispatch_fee'].sum()
    
    # Calculate global converted/unconverted dispatches
    disp_mask = df_slice['is_dispatch_fee']
    conv_mask = df_slice['is_conversion'] == 1
    total_conv_disp = (disp_mask & conv_mask).sum()
    total_unconv_disp = (disp_mask & ~conv_mask).sum()
    
    total_disp_est = df_slice['has_estimate'].sum()
    total_zero = df_slice['is_zero_invoice'].sum()
    total_paid = (df_slice['payment_category'] == 'Paid').sum()
    total_partial = (df_slice['payment_category'] == 'Partially Paid').sum()
    total_unpaid = (df_slice['payment_category'] == 'Unpaid').sum()
    total_conv = df_slice['is_conversion'].sum()
    
    global_rate = (total_conv / total_inv * 100) if total_inv > 0 else 0
    avg_rev_per_member = total_rev / len(bar_stats) if len(bar_stats) > 0 else 0
    
    # Calculate average acceptance rate
    total_est = sum(m['total_estimates'] for m in acceptance_rates if m['member_name'] in bar_stats['member_name'].values)
    total_acc = sum(m['accepted_estimates'] for m in acceptance_rates if m['member_name'] in bar_stats['member_name'].values)
    avg_acc_rate = (total_acc / total_est * 100) if total_est > 0 else 0

    avg_row = pd.DataFrame([{
        'member_name': 'Company Average',
        'total_work_orders': total_wo,
        'total_invoices': total_inv,
        'total_revenue': avg_rev_per_member,
        'dispatch_fees_only': total_disp,
        'converted_dispatches': total_conv_disp,
        'unconverted_dispatches': total_unconv_disp,
        'dispatch_with_estimate': total_disp_est,
        'zero_invoices': total_zero,
        'paid_invoices': total_paid,
        'partial_paid': total_partial,
        'unpaid_invoices': total_unpaid,
        'conv_inv': total_conv,
        'conversion_rate': global_rate,
        'avg_sale': (total_rev / total_conv) if total_conv > 0 else 0,
        'rev_per_lead': (total_rev / total_inv) if total_inv > 0 else 0,
        'acceptance_rate': avg_acc_rate
    }])
    
    plot_data = pd.concat([bar_stats, avg_row])
    plot_data['label_text'] = plot_data.apply(lambda x: f"{x['conversion_rate']:.1f}%\n${x['total_revenue']:,.0f}", axis=1)
    
    bar_chart = alt.Chart(plot_data).mark_bar().encode(
        x=alt.X('member_name:N', sort='-y', title='Professional', axis=alt.Axis(labelAngle=0)),
        y=alt.Y('conversion_rate:Q', title='Conversion Rate (%)'),
        color=alt.Color('member_name:N', legend=None, scale=COLOR_SCALE),
        tooltip=[
            alt.Tooltip('member_name:N', title='Professional'),
            alt.Tooltip('total_work_orders:Q', title='Total Work Orders'),
            alt.Tooltip('total_invoices:Q', title='Total Invoices'),
            alt.Tooltip('total_revenue:Q', format='$,.2f', title='Total Revenue'),
            alt.Tooltip('dispatch_fees_only:Q', title='Total Dispatch Fees'),
            alt.Tooltip('converted_dispatches:Q', title='Converted Dispatches'),
            alt.Tooltip('unconverted_dispatches:Q', title='Unconverted Dispatches (Lost)'),
            alt.Tooltip('dispatch_with_estimate:Q', title='Dispatches w/ Estimate'),
            alt.Tooltip('zero_invoices:Q', title='$0 Invoices'),
            alt.Tooltip('paid_invoices:Q', title='Paid Invoices'),
            alt.Tooltip('partial_paid:Q', title='Partially Paid'),
            alt.Tooltip('unpaid_invoices:Q', title='Unpaid Invoices'),
            alt.Tooltip('conversion_rate:Q', format='.1f', title='Conversion Rate %'),
            alt.Tooltip('acceptance_rate:Q', format='.1f', title='Est. Acceptance Rate %'),
            alt.Tooltip('avg_sale:Q', format='$,.2f', title='Average Sale'),
            alt.Tooltip('rev_per_lead:Q', format='$,.2f', title='Revenue Per Lead')
        ]
    ).properties(title=title, height=500)
    
    text = bar_chart.mark_text(align='center', baseline='bottom', dy=-5, lineBreak='\n').encode(text='label_text:N')
    
    return bar_chart + text, plot_data

chart, chart_data = build_bar_chart(last_month_df, f"Conversion Rate - {month_name}")
if chart:
    st.altair_chart(chart, use_container_width=True)
    
    with st.expander("Detailed Summary Data (CSV)"):
        st.dataframe(chart_data)
        st.download_button(
            label="Download Summary CSV",
            data=chart_data.to_csv(index=False).encode('utf-8'),
            file_name=f"conversion_summary_{month_name}.csv",
            mime='text/csv'
        )


# ================================
# CUSTOM DATE RANGE
# ================================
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
    c_start_dt = pd.Timestamp(custom_start)
    c_end_dt = pd.Timestamp(custom_end) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    
    custom_df = df[(df['created_at'] >= c_start_dt) & (df['created_at'] <= c_end_dt)]
    
    st.write(f"**Analyzing:** {custom_start} to {custom_end} ({len(custom_df)} work orders)")
    
    custom_chart, custom_data = build_bar_chart(custom_df, f"Conversion Rate ({custom_start} - {custom_end})")
    if custom_chart:
        st.altair_chart(custom_chart, use_container_width=True)
        st.download_button(
            label="Download Custom Range CSV",
            data=custom_data.to_csv(index=False).encode('utf-8'),
            file_name=f"conversion_summary_{custom_start}_{custom_end}.csv",
            mime='text/csv',
            key='custom_csv_dl'
        )

# Footer
st.markdown("---")
st.caption(f"Data last synced: Check `metrics_v2.db` | Work Orders: {len(work_orders)}")

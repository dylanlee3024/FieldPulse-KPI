"""
Metrics Calculation Module v2
Work-order-first approach with backward-looking matching logic.
Calculates conversion rates, estimate acceptance rates, and revenue per lead.
"""
import sqlite3
import json
from datetime import datetime, timedelta
from collections import defaultdict
import database_v2 as db

# Constants
DISPATCH_FEES = [119.00, 270.00, 107.10]
ESTIMATE_EXPIRY_DAYS = 60

def is_dispatch_fee(amount):
    """Check if an amount is a dispatch fee."""
    if amount is None:
        return False
    return round(float(amount), 2) in DISPATCH_FEES

def get_work_orders_with_metrics():
    """
    Load work orders with their linked invoices and estimates.
    Returns a list of work order dicts with calculated metrics.
    """
    conn = db.get_connection()
    c = conn.cursor()
    
    results = []
    
    try:
        # Get all work orders
        c.execute('''
            SELECT * FROM work_orders 
            ORDER BY created_at DESC
        ''')
        work_orders = c.fetchall()
        
        # 1. Load ALL invoices
        c.execute('SELECT * FROM invoices')
        all_invoices = [dict(inv) for inv in c.fetchall()]
        
        # Index invoices
        invoices_by_wo = defaultdict(list)
        invoices_by_customer = defaultdict(list)
        
        for inv in all_invoices:
            wo_id = inv.get('work_order_id')
            c_id = inv.get('customer_id')
            
            if wo_id:
                invoices_by_wo[wo_id].append(inv)
                
            if c_id:
                invoices_by_customer[c_id].append(inv)
                
        # Track used invoices to avoid double counting
        used_invoice_ids = set()
        
        for wo in work_orders:
            wo_dict = dict(wo)
            wo_id = wo_dict['id']
            c_id = wo_dict.get('customer_id')
            wo_created_str = wo_dict.get('created_at')
            
            # Parse member names from JSON
            member_names_json = wo_dict.get('member_names', '[]')
            try:
                wo_dict['member_list'] = json.loads(member_names_json) if member_names_json else []
            except:
                wo_dict['member_list'] = []
            
            # --- LINKING INVOICES ---
            assigned_invoices = []
            
            # A. Explicit Links
            explicit = invoices_by_wo.get(wo_id, [])
            for inv in explicit:
                assigned_invoices.append(inv)
                used_invoice_ids.add(inv['id'])
                inv['link_type'] = 'explicit'
            
            # B. Orphan Linking (if invoice not already used)
            # Only if we have a customer ID and date
            if c_id and wo_created_str:
                try:
                    wo_dt = datetime.strptime(wo_created_str[:10], "%Y-%m-%d")
                    candidates = invoices_by_customer.get(c_id, [])
                    
                    for inv in candidates:
                        if inv['id'] in used_invoice_ids:
                            continue
                            
                        # Check date proximity
                        inv_date_str = inv.get('invoiced_date')
                        if not inv_date_str:
                            continue
                            
                        inv_dt = datetime.strptime(inv_date_str[:10], "%Y-%m-%d")
                        days_diff = (inv_dt - wo_dt).days
                        
                        # Window: Invoice created within -2 days to +60 days of Job
                        if -2 <= days_diff <= 60:
                            # LINK IT!
                            inv['link_type'] = 'orphan_match'
                            inv['match_days_diff'] = days_diff
                            assigned_invoices.append(inv)
                            used_invoice_ids.add(inv['id'])
                            
                except Exception as e:
                    # Ignore date parse errors
                    pass
            
            wo_dict['invoices'] = assigned_invoices
            
            # Combine invoice totals
            total_invoice_amount = sum(inv.get('total_amount', 0) or 0 for inv in assigned_invoices)
            total_amount_paid = sum(inv.get('amount_paid', 0) or 0 for inv in assigned_invoices)
            wo_dict['combined_invoice_total'] = total_invoice_amount
            wo_dict['combined_amount_paid'] = total_amount_paid
            wo_dict['has_dispatch_fee_only'] = (
                len(assigned_invoices) == 1 and 
                assigned_invoices[0].get('is_dispatch_fee', 0) == 1
            )
            
            results.append(wo_dict)
        
        # Link estimates using fuzzy matching (same customer, created close to job start)
        # 1. Load all estimates grouped by customer_id
        c.execute('SELECT * FROM estimates')
        all_estimates = [dict(est) for est in c.fetchall()]
        customer_estimates = defaultdict(list)
        for est in all_estimates:
            c_id = est.get('customer_id')
            if c_id:
                customer_estimates[c_id].append(est)
                
        # 2. Attach estimates to work orders
        for wo in results:
            c_id = wo.get('customer_id')
            if not c_id:
                wo['estimates'] = []
                continue
                
            wo_created_str = wo.get('created_at')
            if not wo_created_str:
                wo['estimates'] = []
                continue
                
            try:
                wo_dt = datetime.strptime(wo_created_str[:10], "%Y-%m-%d")
            except:
                wo['estimates'] = []
                continue
                
            candidates = customer_estimates.get(c_id, [])
            matched = []
            
            for est in candidates:
                est_created_str = est.get('created_at')
                if not est_created_str:
                    continue
                    
                try:
                    est_dt = datetime.strptime(est_created_str[:10], "%Y-%m-%d")
                    
                    # Fuzzy Window: Est created between job start and +14 days after
                    days_diff = (est_dt - wo_dt).days
                    if -1 <= days_diff <= 14:
                        matched.append(est)
                except:
                    continue
            
            wo['estimates'] = matched
            wo['has_estimate'] = 1 if matched else 0
        
        return results
        
    finally:
        conn.close()

def calculate_member_metrics(work_orders, include_no_invoice=True, include_zero_invoice=True, attribution_months=3, conversion_payment_statuses=['Paid', 'Partially Paid']):
    """
    Calculate metrics per service professional using work-order-first logic.
    
    Args:
        work_orders: List of work order dicts from get_work_orders_with_metrics()
        include_zero_invoices: Whether to count $0 invoices as opportunities
        attribution_months: Number of months for backward matching window
        conversion_payment_statuses: List of allowed payment statuses for a conversion ['Paid', 'Partially Paid', 'Unpaid']
    
    Returns:
        Dict of member_name -> metrics dict
    """
    # Build customer id -> work orders mapping for backward matching
    customer_work_orders = defaultdict(list)
    for wo in work_orders:
        customer_id = wo.get('customer_id')
        if customer_id:
            customer_work_orders[customer_id].append(wo)
    
    # Sort each customer's work orders by date (newest first)
    for customer_id in customer_work_orders:
        customer_work_orders[customer_id].sort(
            key=lambda x: x.get('created_at', '') or '',
            reverse=True
        )
    
    # Track which work orders are "secondary" (linked to an earlier dispatch)
    secondary_work_orders = set()
    linked_dispatches = set()  # Dispatch work orders that have a follow-up
    
    # Attribution window in days
    window_days = attribution_months * 30
    
    # BACKWARD MATCHING: Find dispatches that link to later work
    for customer_id, customer_wos in customer_work_orders.items():
        for i, wo in enumerate(customer_wos):
            invoices = wo.get('invoices', [])
            
            # Check if this work order has a real invoice (not just dispatch)
            has_real_invoice = False
            total_amount = wo.get('combined_invoice_total', 0)
            
            for inv in invoices:
                inv_total = inv.get('total_amount', 0)
                if inv_total and not is_dispatch_fee(inv_total):
                    has_real_invoice = True
                    break
            
            # If this has a real invoice, look BACKWARD for a dispatch to link
            if has_real_invoice and total_amount > 0:
                wo_date = wo.get('created_at', '')
                
                for j in range(i + 1, len(customer_wos)):  # Look at older work orders
                    earlier_wo = customer_wos[j]
                    earlier_date = earlier_wo.get('created_at', '')
                    
                    # Check if within attribution window
                    if wo_date and earlier_date:
                        try:
                            wo_dt = datetime.strptime(wo_date[:10], "%Y-%m-%d")
                            earlier_dt = datetime.strptime(earlier_date[:10], "%Y-%m-%d")
                            days_diff = (wo_dt - earlier_dt).days
                            
                            if days_diff > window_days:
                                break  # Outside window, stop looking
                            
                            if days_diff < 0:
                                continue  # Earlier WO is actually newer, skip
                        except:
                            continue
                    
                    # Check if earlier work order is a dispatch-only
                    earlier_total = earlier_wo.get('combined_invoice_total', 0)
                    if is_dispatch_fee(earlier_total):
                        # Found a dispatch to link!
                        linked_dispatches.add(earlier_wo['id'])
                        # This work order is "secondary" - credit goes to dispatch opener
                        # But we need to check if same member...
                        break
    
    # Calculate metrics per member
    member_metrics = defaultdict(lambda: {
        'opportunities': 0,
        'conversions': 0,
        'pending_credit': 0.0,  # Partial credit from pending estimates
        'revenue': 0.0,
        'work_orders': [],
        'conversion_rate': 0.0
    })
    
    # Get member acceptance rates
    acceptance_rates = {}
    conn = db.get_connection()
    c = conn.cursor()
    c.execute('SELECT member_name, acceptance_rate FROM member_stats')
    for row in c.fetchall():
        acceptance_rates[row['member_name']] = row['acceptance_rate']
    conn.close()
    
    now = datetime.now()
    expiry_cutoff = now - timedelta(days=ESTIMATE_EXPIRY_DAYS)
    
    for wo in work_orders:
        wo_id = wo['id']
        member_list = wo.get('member_list', [])
        invoices = wo.get('invoices', [])
        estimates = wo.get('estimates', [])
        
        total_amount = wo.get('combined_invoice_total', 0) or 0
        amount_paid = wo.get('combined_amount_paid', 0) or 0
        
        # Determine filtering based on flags
        if not invoices:
            total_amount = 0
            if not include_no_invoice:
                continue
        elif total_amount == 0:
            if not include_zero_invoice:
                continue
        
        # Determine Payment Status
        payment_status = "Unpaid"
        if amount_paid >= total_amount and total_amount > 0:
            payment_status = "Paid"
        elif amount_paid > 0.01:
            payment_status = "Partially Paid"
            
        is_paid_enough = payment_status in conversion_payment_statuses
        
        # Determine conversion status for this work order
        is_dispatch_only = wo.get('has_dispatch_fee_only', False) or is_dispatch_fee(total_amount)
        is_linked_dispatch = wo_id in linked_dispatches
        
        # Attribution logic per member
        for member_name in member_list:
            if not member_name:
                continue
            
            metrics = member_metrics[member_name]
            metrics['work_orders'].append(wo_id)
            
            # Determine opportunity and conversion
            is_opportunity = True
            is_conversion = False
            pending_credit = 0.0
            
            if is_dispatch_only:
                # Dispatch-only work order
                if is_linked_dispatch:
                    # This dispatch led to follow-up work = conversion
                    # For linked dispatches, verify the follow-up work's payment status?
                    # Actually, the follow-up work is a separate opportunity.
                    # But the dispatch itself is "converted" if it led to work.
                    # We usually consider a linked dispatch a conversion regardless of payment of the dispatch fee itself,
                    # EXCEPT if the user strictly wants "Paid".
                    # However, usually the "Paid" filter applies to the REVENUE generating job.
                    # Let's apply the filter to the dispatch fee itself if it's the only thing.
                    if is_paid_enough:
                        is_conversion = True
                else:
                    # Check for pending estimates (potential conversion)
                    for est in estimates:
                        has_invoice = est.get('has_linked_invoice', 0)
                        is_expired = est.get('is_expired', 0)
                        
                        if has_invoice:
                            # Estimate was accepted -> Check if invoiced?
                            # Usually accepted estimate means job created -> invoice created.
                            # If we require PAID, we might need to check that invoice.
                            # But for now, let's treat accepted estimate as conversion 
                            # ONLY IF we aren't strict about payment, OR if we can find the invoice.
                            # Since we don't easy link to the future invoice here, let's assume valid.
                            if 'Unpaid' in conversion_payment_statuses:
                                is_conversion = True
                            break
                        elif not is_expired:
                            # Pending estimate - use acceptance rate for partial credit
                            rate = acceptance_rates.get(member_name, 0.5)
                            pending_credit = max(pending_credit, rate)
                    
                    if not is_conversion and not pending_credit:
                        # Dispatch with expired/no estimate = lost opportunity
                        is_conversion = False
            else:
                # Real work invoice (not dispatch fee)
                if total_amount > 0:
                    if is_paid_enough:
                        is_conversion = True
                else:
                    # $0 invoice = opportunity but not conversion
                    is_conversion = False
            
            # Update metrics
            metrics['opportunities'] += 1
            if is_conversion:
                metrics['conversions'] += 1
            else:
                metrics['pending_credit'] += pending_credit
            metrics['revenue'] += amount_paid
    
    # Calculate conversion rates
    for member_name, metrics in member_metrics.items():
        opps = metrics['opportunities']
        convs = metrics['conversions'] + metrics['pending_credit']
        metrics['conversion_rate'] = (convs / opps * 100) if opps > 0 else 0.0
        metrics['adjusted_conversions'] = convs
    
    return dict(member_metrics)

def get_metrics_dataframe(include_no_invoice=True, include_zero_invoice=True, attribution_months=3, conversion_payment_statuses=['Paid', 'Partially Paid']):
    """
    Get metrics in a format suitable for pandas DataFrame.
    Returns a list of dicts for each work order with member attribution.
    """
    work_orders = get_work_orders_with_metrics()
    
    # Build customer id -> work orders mapping for backward matching
    customer_work_orders = defaultdict(list)
    for wo in work_orders:
        customer_id = wo.get('customer_id')
        if customer_id:
            customer_work_orders[customer_id].append(wo)
    
    # Sort each customer's work orders by date (newest first)
    for customer_id in customer_work_orders:
        customer_work_orders[customer_id].sort(
            key=lambda x: x.get('created_at', '') or '',
            reverse=True
        )
    
    # Track which work orders are linked dispatches
    linked_dispatches = set()
    window_days = attribution_months * 30
    
    # BACKWARD MATCHING: Find dispatches that link to later work
    for customer_id, customer_wos in customer_work_orders.items():
        for i, wo in enumerate(customer_wos):
            invoices = wo.get('invoices', [])
            
            # Check if this work order has a real invoice (not just dispatch)
            has_real_invoice = False
            total_amount = wo.get('combined_invoice_total', 0)
            
            for inv in invoices:
                inv_total = inv.get('total_amount', 0)
                if inv_total and not is_dispatch_fee(inv_total):
                    has_real_invoice = True
                    break
            
            # If this has a real invoice, look BACKWARD for a dispatch to link
            if has_real_invoice and total_amount > 0:
                wo_date = wo.get('created_at', '')
                
                for j in range(i + 1, len(customer_wos)):  # Look at older work orders
                    earlier_wo = customer_wos[j]
                    earlier_date = earlier_wo.get('created_at', '')
                    
                    # Check if within attribution window
                    if wo_date and earlier_date:
                        try:
                            wo_dt = datetime.strptime(wo_date[:10], "%Y-%m-%d")
                            earlier_dt = datetime.strptime(earlier_date[:10], "%Y-%m-%d")
                            days_diff = (wo_dt - earlier_dt).days
                            
                            if days_diff > window_days:
                                break  # Outside window, stop looking
                            
                            if days_diff < 0:
                                continue  # Earlier WO is actually newer, skip
                        except:
                            continue
                    
                    # Check if earlier work order is a dispatch-only
                    earlier_total = earlier_wo.get('combined_invoice_total', 0)
                    if is_dispatch_fee(earlier_total):
                        # Found a dispatch to link!
                        linked_dispatches.add(earlier_wo['id'])
                        break
    
    rows = []
    for wo in work_orders:
        wo_id = wo['id']
        member_list = wo.get('member_list', [])
        customer_id = wo.get('customer_id')
        created_at = wo.get('created_at', '')
        
        invoices = wo.get('invoices', [])
        estimates = wo.get('estimates', [])
        
        total_amount = wo.get('combined_invoice_total', 0) or 0
        amount_paid = wo.get('combined_amount_paid', 0) or 0
        
        has_invoice = len(invoices) > 0
        
        # Filtering logic
        if not has_invoice:
            total_amount = 0
            if not include_no_invoice:
                continue
        elif total_amount == 0:
            if not include_zero_invoice:
                continue
        
        # Determine Payment Status
        payment_status = "Unpaid"
        if amount_paid >= total_amount and total_amount > 0:
            payment_status = "Paid"
        elif amount_paid > 0.01:
            payment_status = "Partially Paid"
            
        is_paid_enough = payment_status in conversion_payment_statuses
        
        is_dispatch_fee_only = wo.get('has_dispatch_fee_only', False) or is_dispatch_fee(total_amount)
        is_linked = wo_id in linked_dispatches
        
        # Calculate accurate conversion status
        is_conversion = 0
        if is_dispatch_fee_only:
            # Dispatch - only counts as conversion if linked to follow-up work
            if is_linked:
                # Same check as above: Only count dispatch if paid, if that's what the query requires?
                # Usually dispatch fee payment status matters less if it led to a job.
                # But to be consistent with the other function:
                if is_paid_enough:
                    is_conversion = 1
        else:
            # Real invoice (not dispatch fee)
            if total_amount > 0:
                if is_paid_enough:
                    is_conversion = 1
        
        # detailed info
        linked_inv_ids = [str(inv['id']) for inv in invoices]
        linked_est_ids = [str(est['id']) for est in estimates]
        inv_match_types = [inv.get('link_type', 'unknown') for inv in invoices]
        
        for member_name in member_list:
            if not member_name:
                continue
            
            rows.append({
                'work_order_id': wo_id,
                'member_name': member_name,
                'customer_id': customer_id,
                'created_at': created_at,
                'total_amount': total_amount,
                'amount_paid': amount_paid,
                'is_dispatch_fee': is_dispatch_fee_only,
                'is_linked_dispatch': is_linked,
                'has_estimate': wo.get('has_estimate', 0),
                'has_invoice': has_invoice,
                'is_conversion': is_conversion,
                'linked_invoice_ids': ", ".join(linked_inv_ids),
                'linked_estimate_ids': ", ".join(linked_est_ids),
                'invoice_match_types': ", ".join(inv_match_types)
            })
    
    return rows

if __name__ == "__main__":
    print("Loading work orders...")
    work_orders = get_work_orders_with_metrics()
    print(f"Loaded {len(work_orders)} work orders")
    
    print("\nCalculating member metrics...")
    metrics = calculate_member_metrics(work_orders)
    
    print("\n" + "="*60)
    print("MEMBER METRICS SUMMARY")
    print("="*60)
    
    for member, m in sorted(metrics.items(), key=lambda x: x[1]['conversion_rate'], reverse=True):
        print(f"\n{member}:")
        print(f"  Opportunities: {m['opportunities']}")
        print(f"  Conversions: {m['conversions']}")
        print(f"  Pending Credit: {m['pending_credit']:.2f}")
        print(f"  Conversion Rate: {m['conversion_rate']:.1f}%")
        print(f"  Revenue: ${m['revenue']:,.2f}")

"""
Sync Work Orders Script v2
Fetches work orders (jobs) from FieldPulse and syncs to local database.
Work-order-first approach: fetches jobs, then links invoices and estimates.
"""
import fieldpulse_v2 as fp
import database_v2 as db
from datetime import datetime, timedelta
import time
import sys

# Sync Configuration
START_DATE_STR = "2025-01-10"
ESTIMATE_EXPIRY_DAYS = 60  # Estimates older than this without invoice = expired

def parse_date(date_str):
    """Parse a date string to datetime object."""
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            return datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            return None



def main(test_limit=None):
    """
    Main sync function.
    
    Args:
        test_limit: If set, limit the number of work orders to process (for testing)
    """
    start_dt = datetime.strptime(START_DATE_STR, "%Y-%m-%d")
    end_dt = datetime.now()
    expiry_cutoff = datetime.now() - timedelta(days=ESTIMATE_EXPIRY_DAYS)
    
    print(f"Starting Work Order Sync...")
    print(f"Time Range: {START_DATE_STR} to {end_dt.strftime('%Y-%m-%d')}")
    print(f"Estimate Expiry Cutoff: {expiry_cutoff.strftime('%Y-%m-%d')}")
    
    # Initialize database
    db.init_db()
    
    # Pre-fetch users for speed
    fp.prefetch_users()
    
    work_order_count = 0
    invoice_count = 0
    estimate_count = 0
    
    # Track members for acceptance rate calculation
    member_estimates = {}  # member_name -> {'total': 0, 'accepted': 0}
    
    print("\nFetching work orders...")
    
    # Iterate through all jobs (work orders)
    for job in fp.get_all_jobs(limit=1000): # Increased limit or use generator properly
        try:
            job_id = job.get('id')
            if not job_id:
                continue
            
            # Test limit for development
            if test_limit and work_order_count >= test_limit:
                print(f"  Reached test limit of {test_limit} work orders.")
                break
            
            # Parse dates
            created_at_str = job.get('created_at')
            created_at = parse_date(created_at_str)
            
            # Skip if outside date range
            if created_at:
                if created_at < start_dt:
                    # We're past our date range, stop (assuming sorted by created_at desc)
                    print(f"  Reached work orders before {START_DATE_STR}. Stopping.")
                    break
                if created_at > end_dt:
                    continue
            
            # Extract customer info
            # API returns customer_id at top level, not in nested customer object
            customer_id = job.get('customer_id')
            if not customer_id:
                # Fallback to nested customer object if needed
                customer = job.get('customer', {})
                customer_id = customer.get('id') if customer else None
            
            # Extract assigned members
            member_names = fp.get_job_assigned_members(job)
            
            # Fetch linked invoices
            invoices = fp.get_invoices_by_job_id(job_id)
            has_invoice = len(invoices) > 0
            
            # ---- UPSERT WORK ORDER ----
            # Note: has_estimate will be updated later/calculated dynamically or we leave it 0 here
            # and let metrics calc handle it. For now, we set it to 0 as we don't know yet.
            wo_data = {
                'id': job_id,
                'cuid': job.get('cuid'),
                'job_type': job.get('job_type'),
                'customer_id': customer_id,
                'created_at': created_at_str,
                'start_time': job.get('start_time'),
                'end_time': job.get('end_time'),
                'status': job.get('status'),
                'member_names': member_names,
                'has_invoice': 1 if has_invoice else 0,
                'has_estimate': 0 
            }
            db.upsert_work_order(wo_data)
            work_order_count += 1
            
            # ---- PROCESS INVOICES ----
            total_invoice_amount = 0
            total_amount_paid = 0
            
            for inv in invoices:
                inv_id = inv.get('id')
                if not inv_id:
                    continue
                
                total_amount = float(inv.get('total', 0) or 0)
                amount_unpaid = float(inv.get('amount_unpaid', 0) or 0)
                amount_paid = total_amount - amount_unpaid
                
                total_invoice_amount += total_amount
                total_amount_paid += amount_paid
                
                inv_data = {
                    'id': inv_id,
                    'cuid': inv.get('cuid'),
                    'work_order_id': job_id,
                    'customer_id': customer_id,
                    'invoiced_date': inv.get('invoiced_date'),
                    'total_amount': total_amount,
                    'amount_paid': amount_paid,
                    'status': inv.get('status'),
                    'is_dispatch_fee': 1 if db.is_dispatch_fee(total_amount) else 0
                }
                db.upsert_invoice(inv_data)
                invoice_count += 1
            
            # Progress indicator
            if work_order_count % 25 == 0:
                print(f"  Processed {work_order_count} work orders, {invoice_count} invoices...")
            
            # Rate limiting
            time.sleep(0.01)
            
        except Exception as e:
            print(f"Error syncing work order {job.get('id')}: {e}")
            # import traceback
            # traceback.print_exc()

    print("\nfetching ALL estimates...")
    # Fetch all estimates globally
    
    # We need to iterate carefully. If we want all estimates since START_DATE,
    # we can try to rely on sort order if available, or just fetch a large batch.
    # The API might not support filtering by date easily, so we fetch and filter.
    
    estimates_processed = 0
    
    for est in fp.get_all_estimates(limit=1000): # Use generator
        try:
            est_id = est.get('id')
            if not est_id:
                continue
            
            # Parse date
            est_created_str = est.get('created_at')
            est_created = parse_date(est_created_str)
            
            # Filter by date
            if est_created:
                if est_created < start_dt:
                     # If sorted desc, we could break. If not sure, continue.
                     # FieldPulse API default sort seems to be created_at desc.
                     # BUT if the sort isn't perfect, we might miss data. 
                     # Let's count skips but NOT break immediately unless we see many in a row.
                     # For safety, let's just continue for now.
                     # print(f"  Skipping estimate from {est_created_str} (before start date)")
                     continue
            
            # Link to Job? 
            # We check if 'job_id' exists in the estimate object (it might, even if getting list by job didn't work?)
            # Or we just leave it None and let metrics script do the fuzzy matching.
            # We'll save 'job_id' if present, but relying on customer_id is key.
            linked_job_id = est.get('job_id')
            
            # Extract customer
            customer = est.get('customer', {})
            customer_id = customer.get('id')
            
            total_amount = float(est.get('total', 0) or 0)
            
            # Determine if estimate has been accepted (has linked invoice)
            has_linked_invoice = fp.estimate_has_invoice(est)
            
            # Check if estimate is expired
            is_expired = False
            if not has_linked_invoice and est_created:
                if est_created < expiry_cutoff:
                    is_expired = True
            
            # Get member
            est_member = None
            author_id = est.get('author_id')
            if author_id:
                est_member = fp.get_user_name(author_id)
            
            # Track for acceptance rate calculation
            if est_member:
                if est_member not in member_estimates:
                    member_estimates[est_member] = {'total': 0, 'accepted': 0}
                
                if has_linked_invoice or is_expired:
                    member_estimates[est_member]['total'] += 1
                    if has_linked_invoice:
                        member_estimates[est_member]['accepted'] += 1
            
            est_data = {
                'id': est_id,
                'cuid': est.get('cuid'),
                'work_order_id': linked_job_id, # Might be None
                'customer_id': customer_id,
                'created_at': est_created_str,
                'total_amount': total_amount,
                'member_name': est_member,
                'has_linked_invoice': 1 if has_linked_invoice else 0,
                'is_expired': 1 if is_expired else 0
            }
            db.upsert_estimate(est_data)
            estimate_count += 1
            estimates_processed += 1
            
            if test_limit and estimates_processed >= test_limit:
                print(f"  Reached test limit of {test_limit} estimates.")
                break
            
            if estimates_processed % 50 == 0:
                print(f"  Processed {estimate_count} estimates...")
                
        except Exception as e:
            print(f"Error syncing estimate {est.get('id')}: {e}")

    # ---- FETCH ALL INVOICES (To catch orphans) ----
    print("\nFetching ALL invoices to ensure complete coverage...")
    invoices_processed = 0
    # Retrieve all invoices since start_dt
    for inv in fp.get_all_invoices(limit=1000):
        try:
            inv_id = inv.get('id')
            if not inv_id:
                continue
                
            # Date Check
            inv_date_str = inv.get('invoiced_date')
            updated_at_str = inv.get('updated_at')
            
            # Try to use updated_at for safe stopping if API sorts by it
            updated_at = parse_date(updated_at_str)
            if updated_at and updated_at < start_dt:
                print(f"  Reached invoices updated before {START_DATE_STR}. Stopping invoice fetch.")
                break
                
            # Also check invoiced_date to filter relevant ones
            inv_date = parse_date(inv_date_str)
            # If invoice is older than start date but was updated recently, we might process it,
            # but for metrics we usually care about the invoice date. 
            # Let's include everything updated recently, but we can filter later.
            
            # Get Job ID if present (might link to a job we didn't fetch if it's old, or loose link)
            job_id = inv.get('job_id')
            
            # Get Customer
            customer = inv.get('customer', {})
            customer_id = customer.get('id')
            
            total_amount = float(inv.get('total', 0) or 0)
            amount_unpaid = float(inv.get('amount_unpaid', 0) or 0)
            amount_paid = total_amount - amount_unpaid
            
            inv_data = {
                'id': inv_id,
                'cuid': inv.get('cuid'),
                'work_order_id': job_id,
                'customer_id': customer_id,
                'invoiced_date': inv_date_str,
                'total_amount': total_amount,
                'amount_paid': amount_paid,
                'status': inv.get('status'),
                'is_dispatch_fee': 1 if db.is_dispatch_fee(total_amount) else 0
            }
            db.upsert_invoice(inv_data)
            invoice_count += 1
            invoices_processed += 1
            
            if test_limit and invoices_processed >= test_limit:
                print(f"  Reached test limit of {test_limit} invoices.")
                break
            
            if invoices_processed % 50 == 0:
                print(f"  Processed {invoices_processed} additional invoices...")
                
        except Exception as e:
            print(f"Error syncing invoice {inv.get('id')}: {e}")
    # Update member acceptance rates
    print("\nUpdating member acceptance rates...")
    for member_name, stats in member_estimates.items():
        if stats['total'] > 0:
            db.update_member_acceptance_rate(
                member_name,
                stats['total'],
                stats['accepted']
            )
            rate = (stats['accepted'] / stats['total']) * 100
            print(f"  {member_name}: {stats['accepted']}/{stats['total']} ({rate:.1f}%)")
    
    print(f"\n{'='*50}")
    print(f"Sync Complete!")
    print(f"  Work Orders: {work_order_count}")
    print(f"  Invoices: {invoice_count}")
    print(f"  Estimates: {estimate_count}")
    print(f"{'='*50}")

if __name__ == "__main__":
    # Check for test-limit argument
    test_limit = None
    for arg in sys.argv[1:]:
        if arg.startswith('--test-limit='):
            try:
                test_limit = int(arg.split('=')[1])
                print(f"Running in test mode with limit: {test_limit}")
            except:
                pass
    
    main(test_limit=test_limit)

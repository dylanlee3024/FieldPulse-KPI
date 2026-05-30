import fieldpulse
import database
from datetime import datetime
import time

# Sync Configuration: Fetch all historical data since Jan 1st 2025
# In the future, this could be dynamic (e.g. "last synced date")
# Sync Configuration: Fetch all historical data since Jan 1st 2025
START_DATE_STR = "2025-06-01"

def parse_date(date_str):
    if not date_str:
        return None
    try:
        return datetime.strptime(date_str, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None

def main():
    start_dt = datetime.strptime(START_DATE_STR, "%Y-%m-%d")
    # End Date is NOW
    end_dt = datetime.now()
    END_DATE_STR = end_dt.strftime("%Y-%m-%d")

    print(f"Starting Database Sync...")
    print(f"Time Range: {START_DATE_STR} to {END_DATE_STR}")
    
    # Pre-fetch users for speed
    fieldpulse.prefetch_users()
    
    count = 0
    synced_count = 0
    
    # Iterate all invoices
    for invoice in fieldpulse.get_all_invoices(limit=50):
        try:
            # 1. Parse Basic Data
            inv_id = invoice.get('id')
            cuid = invoice.get('cuid')
            
            # Skip invalid
            if not inv_id: continue

            # 2. Date Checks & Safe Stopping
            updated_at_str = invoice.get('updated_at')
            updated_at = parse_date(updated_at_str)
            
            # Safe Stop: If we hit a record updated BEFORE our window, we can stop 
            # (assuming API sorts by updated_at desc)
            if updated_at and updated_at < start_dt:
                print(f"  Reached invoice updated on {updated_at_str} (older than start date). Stopping Sync.")
                break

            # Date Filtering (Invoiced Date)
            inv_date_str = invoice.get('invoiced_date')
            inv_date = parse_date(inv_date_str)
            
            if not inv_date: continue
            if inv_date > end_dt: continue
            if inv_date < start_dt: continue # It might be old but recently updated? If so, we should probably sync it.
            # Actually, if we filter by Invoiced Date, we should sync it if it falls in the range. 
            # The 'Simple' approach is capturing the year's business.

            # 3. Financials
            total_amount = float(invoice.get('total', 0))
            amount_unpaid = float(invoice.get('amount_unpaid', 0))
            amount_paid = total_amount - amount_unpaid
            status = invoice.get('status')
            
            # 4. Assignments
            job_id = invoice.get('job_id')
            member_names = []
            if job_id:
                members = fieldpulse.get_job_assignments(job_id)
                for m in members:
                    member_names.append(m['name'])
            
            # Customer Name (For linking duplicates)
            cust = invoice.get('customer', {})
            customer_name = ""
            if cust:
                first = cust.get('first_name', '')
                last = cust.get('last_name', '')
                customer_name = f"{first} {last}".strip()
            
            # 5. DB Upsert
            invoice_data = {
                'id': inv_id,
                'cuid': cuid,
                'customer_name': customer_name,
                'invoiced_date': inv_date_str,
                'updated_at': updated_at_str,
                'total_amount': total_amount,
                'amount_paid': amount_paid,
                'status': status
            }
            
            database.upsert_invoice(invoice_data, member_names)
            synced_count += 1
            
            count += 1
            if count % 50 == 0:
                print(f"  Synced {count} invoices...")
                
        except Exception as e:
            print(f"Error syncing invoice: {e}")

    print(f"\nSync Complete. Total Invoices Upserted: {synced_count}")

if __name__ == "__main__":
    main()

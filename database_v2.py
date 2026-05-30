"""
Database module for FieldPulse Metrics v2
Work-order-centric schema for tracking service professional metrics.
"""
import sqlite3
import json
from datetime import datetime, timedelta

DB_NAME = "metrics_v2.db"

def get_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row  # Enable dict-like access
    return conn

def init_db():
    """Initialize the database tables with new work-order-centric schema."""
    conn = get_connection()
    c = conn.cursor()
    
    # Work Orders (Jobs) - Primary table
    c.execute('''
            CREATE TABLE IF NOT EXISTS work_orders (
            id INTEGER PRIMARY KEY,
            cuid TEXT,
            job_type TEXT,
            customer_id INTEGER,
            created_at TEXT,
            start_time TEXT,
            end_time TEXT,
            status INTEGER,
            member_names TEXT,
            has_invoice INTEGER DEFAULT 0,
            has_estimate INTEGER DEFAULT 0
        )
    ''')
    
    # Invoices linked to work orders
    c.execute('''
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY,
            cuid TEXT,
            work_order_id INTEGER,
            customer_id INTEGER,
            invoiced_date TEXT,
            total_amount REAL,
            amount_paid REAL,
            status INTEGER,
            is_dispatch_fee INTEGER DEFAULT 0,
            FOREIGN KEY(work_order_id) REFERENCES work_orders(id)
        )
    ''')
    
    # Estimates with status tracking
    c.execute('''
        CREATE TABLE IF NOT EXISTS estimates (
            id INTEGER PRIMARY KEY,
            cuid TEXT,
            work_order_id INTEGER,
            customer_id INTEGER,
            created_at TEXT,
            total_amount REAL,
            member_name TEXT,
            has_linked_invoice INTEGER DEFAULT 0,
            is_expired INTEGER DEFAULT 0,
            FOREIGN KEY(work_order_id) REFERENCES work_orders(id)
        )
    ''')
    
    # Member statistics for acceptance rates (rolling 6-month window)
    c.execute('''
        CREATE TABLE IF NOT EXISTS member_stats (
            member_name TEXT PRIMARY KEY,
            total_estimates INTEGER DEFAULT 0,
            accepted_estimates INTEGER DEFAULT 0,
            acceptance_rate REAL DEFAULT 0.5,
            last_updated TEXT
        )
    ''')
    
    # Create indices for performance
    c.execute('CREATE INDEX IF NOT EXISTS idx_invoices_work_order ON invoices(work_order_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_estimates_work_order ON estimates(work_order_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_work_orders_customer ON work_orders(customer_id)')
    c.execute('CREATE INDEX IF NOT EXISTS idx_work_orders_created ON work_orders(created_at)')
    
    conn.commit()
    conn.close()
    print("Database v2 initialized.")

def upsert_work_order(wo_data):
    """Insert or Update a work order."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        member_names_json = json.dumps(wo_data.get('member_names', []))
        
        c.execute('''
            INSERT INTO work_orders (id, cuid, job_type, customer_id, 
                                     created_at, start_time, end_time, status, member_names,
                                     has_invoice, has_estimate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                cuid=excluded.cuid,
                job_type=excluded.job_type,
                customer_id=excluded.customer_id,
                created_at=excluded.created_at,
                start_time=excluded.start_time,
                end_time=excluded.end_time,
                status=excluded.status,
                member_names=excluded.member_names,
                has_invoice=excluded.has_invoice,
                has_estimate=excluded.has_estimate
        ''', (
            wo_data['id'],
            wo_data.get('cuid'),
            wo_data.get('job_type'),
            wo_data.get('customer_id'),
            wo_data.get('created_at'),
            wo_data.get('start_time'),
            wo_data.get('end_time'),
            wo_data.get('status'),
            member_names_json,
            wo_data.get('has_invoice', 0),
            wo_data.get('has_estimate', 0)
        ))
        conn.commit()
    except Exception as e:
        print(f"Error upserting work order {wo_data.get('id')}: {e}")
    finally:
        conn.close()

def upsert_invoice(inv_data):
    """Insert or Update an invoice linked to a work order."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        c.execute('''
            INSERT INTO invoices (id, cuid, work_order_id, customer_id, invoiced_date,
                                  total_amount, amount_paid, status, is_dispatch_fee)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                cuid=excluded.cuid,
                work_order_id=excluded.work_order_id,
                customer_id=excluded.customer_id,
                invoiced_date=excluded.invoiced_date,
                total_amount=excluded.total_amount,
                amount_paid=excluded.amount_paid,
                status=excluded.status,
                is_dispatch_fee=excluded.is_dispatch_fee
        ''', (
            inv_data['id'],
            inv_data.get('cuid'),
            inv_data.get('work_order_id'),
            inv_data.get('customer_id'),
            inv_data.get('invoiced_date'),
            inv_data.get('total_amount', 0),
            inv_data.get('amount_paid', 0),
            inv_data.get('status'),
            inv_data.get('is_dispatch_fee', 0)
        ))
        conn.commit()
    except Exception as e:
        print(f"Error upserting invoice {inv_data.get('id')}: {e}")
    finally:
        conn.close()

def upsert_estimate(est_data):
    """Insert or Update an estimate linked to a work order."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        c.execute('''
            INSERT INTO estimates (id, cuid, work_order_id, customer_id, created_at,
                                   total_amount, member_name, has_linked_invoice, is_expired)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                cuid=excluded.cuid,
                work_order_id=excluded.work_order_id,
                customer_id=excluded.customer_id,
                created_at=excluded.created_at,
                total_amount=excluded.total_amount,
                member_name=excluded.member_name,
                has_linked_invoice=excluded.has_linked_invoice,
                is_expired=excluded.is_expired
        ''', (
            est_data['id'],
            est_data.get('cuid'),
            est_data.get('work_order_id'),
            est_data.get('customer_id'),
            est_data.get('created_at'),
            est_data.get('total_amount', 0),
            est_data.get('member_name'),
            est_data.get('has_linked_invoice', 0),
            est_data.get('is_expired', 0)
        ))
        conn.commit()
    except Exception as e:
        print(f"Error upserting estimate {est_data.get('id')}: {e}")
    finally:
        conn.close()

def update_member_acceptance_rate(member_name, total, accepted):
    """Update the acceptance rate for a service professional."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        rate = accepted / total if total > 0 else 0.5  # Default 50% for new members
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        c.execute('''
            INSERT INTO member_stats (member_name, total_estimates, accepted_estimates, acceptance_rate, last_updated)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(member_name) DO UPDATE SET
                total_estimates=excluded.total_estimates,
                accepted_estimates=excluded.accepted_estimates,
                acceptance_rate=excluded.acceptance_rate,
                last_updated=excluded.last_updated
        ''', (member_name, total, accepted, rate, now))
        conn.commit()
    except Exception as e:
        print(f"Error updating acceptance rate for {member_name}: {e}")
    finally:
        conn.close()

def get_member_acceptance_rate(member_name):
    """Get the acceptance rate for a service professional. Returns 0.5 if not found."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        c.execute('SELECT acceptance_rate FROM member_stats WHERE member_name = ?', (member_name,))
        row = c.fetchone()
        return row['acceptance_rate'] if row else 0.5
    except:
        return 0.5
    finally:
        conn.close()

def get_all_member_stats():
    """Get all member statistics."""
    conn = get_connection()
    c = conn.cursor()
    
    try:
        c.execute('SELECT * FROM member_stats ORDER BY acceptance_rate DESC')
        return [dict(row) for row in c.fetchall()]
    except:
        return []
    finally:
        conn.close()

# Dispatch fee amounts
DISPATCH_FEES = [119.00, 270.00, 107.10]

def is_dispatch_fee(amount):
    """Check if an amount is a dispatch fee."""
    return round(amount, 2) in DISPATCH_FEES

if __name__ == "__main__":
    init_db()

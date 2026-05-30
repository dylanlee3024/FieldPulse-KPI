import sqlite3
import os

DB_NAME = "metrics.db"

def get_connection():
    return sqlite3.connect(DB_NAME)

def init_db():
    """Initialize the database tables."""
    conn = get_connection()
    c = conn.cursor()
    
    # Invoices Table
    c.execute('''
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY,
            cuid TEXT,
            customer_name TEXT,
            invoiced_date TEXT,
            updated_at TEXT,
            total_amount REAL,
            amount_paid REAL,
            status INTEGER
        )
    ''')
    
    # Assignments Table (Linking Invoices to Members)
    c.execute('''
        CREATE TABLE IF NOT EXISTS assignments (
            invoice_id INTEGER,
            member_name TEXT,
            PRIMARY KEY (invoice_id, member_name),
            FOREIGN KEY(invoice_id) REFERENCES invoices(id)
        )
    ''')
    
    
    # Estimates Table
    c.execute('''
        CREATE TABLE IF NOT EXISTS estimates (
            id INTEGER PRIMARY KEY,
            cuid TEXT,
            customer_name TEXT,
            created_at TEXT,
            status TEXT,
            total_amount REAL,
            member_name TEXT
        )
    ''')
    
    conn.commit()
    conn.close()
    print("Database initialized.")

def upsert_invoice(invoice_data, members):
    """
    Insert or Update an invoice and its assignments.
    """
    conn = get_connection()
    c = conn.cursor()
    
    try:
        # Check if column exists (migration check)
        try:
            c.execute('SELECT customer_name FROM invoices LIMIT 1')
        except sqlite3.OperationalError:
            print("Migrating DB: Adding customer_name column...")
            c.execute('ALTER TABLE invoices ADD COLUMN customer_name TEXT')
        
        # 1. Upsert Invoice
        c.execute('''
            INSERT INTO invoices (id, cuid, customer_name, invoiced_date, updated_at, total_amount, amount_paid, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                cuid=excluded.cuid,
                customer_name=excluded.customer_name,
                invoiced_date=excluded.invoiced_date,
                updated_at=excluded.updated_at,
                total_amount=excluded.total_amount,
                amount_paid=excluded.amount_paid,
                status=excluded.status
        ''', (
            invoice_data['id'],
            invoice_data['cuid'],
            invoice_data.get('customer_name'),
            invoice_data['invoiced_date'],
            invoice_data['updated_at'],
            invoice_data['total_amount'],
            invoice_data['amount_paid'],
            invoice_data['status']
        ))
        
        # 2. Update Assignments (Delete all for this invoice, then re-insert)
        c.execute('DELETE FROM assignments WHERE invoice_id = ?', (invoice_data['id'],))
        
        for member in members:
            c.execute('INSERT INTO assignments (invoice_id, member_name) VALUES (?, ?)', 
                      (invoice_data['id'], member))
            
        conn.commit()
    except Exception as e:
        print(f"Error upserting invoice {invoice_data.get('cuid')}: {e}")
    finally:
        conn.close()

def upsert_estimate(est_data):
    """
    Insert or Update an estimate.
    """
    conn = get_connection()
    c = conn.cursor()
    
    try:
        c.execute('''
            INSERT INTO estimates (id, cuid, customer_name, created_at, status, total_amount, member_name)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                cuid=excluded.cuid,
                customer_name=excluded.customer_name,
                created_at=excluded.created_at,
                status=excluded.status,
                total_amount=excluded.total_amount,
                member_name=excluded.member_name
        ''', (
            est_data['id'],
            est_data['cuid'],
            est_data.get('customer_name'),
            est_data['created_at'],
            est_data['status'],
            est_data['total_amount'],
            est_data.get('member_name')
        ))
        conn.commit()
    except Exception as e:
        print(f"Error upserting estimate {est_data.get('id')}: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    init_db()

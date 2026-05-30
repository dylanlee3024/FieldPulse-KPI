"""
FieldPulse API Module v2
Work-order-first approach for fetching jobs, estimates, and invoices.
"""
import os
import requests
import json
import time
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from dotenv import load_dotenv

load_dotenv()

# FieldPulse API Configuration
API_KEY = os.environ["FIELDPULSE_API_KEY"]
BASE_URL = os.getenv("FIELDPULSE_BASE_URL", "https://ywe3crmpll.execute-api.us-east-2.amazonaws.com/stage")

HEADERS = {
    "x-api-key": API_KEY,
    "Accept": "application/json"
}

# Session with Retry logic to handle 504 Gateway Timeouts
def get_session():
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[500, 502, 503, 504],
        allowed_methods=["GET", "POST"]
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session

SESSION = get_session()

def make_request(method, endpoint, **kwargs):
    """
    Wrapper to make requests with timeout and global session.
    """
    url = f"{BASE_URL}{endpoint}" if not endpoint.startswith("http") else endpoint
    kwargs.setdefault('timeout', 30)
    
    response = SESSION.request(method, url, **kwargs)
    response.raise_for_status()
    return response

# Caches
USER_CACHE = {}
JOB_CACHE = {}

def prefetch_users():
    """
    Fetch all users and populate the cache to avoid repeated lookups.
    """
    print("  Pre-fetching users...")
    page = 1
    while True:
        try:
            res = make_request("GET", f"/users?limit=100&page={page}")
            data = res.json()
            users = data.get('response', [])
            if not users:
                break
                
            for user in users:
                USER_CACHE[user['id']] = user
            
            page += 1
            time.sleep(0.05)
        except Exception as e:
            print(f"  Warning: Error pre-fetching users page {page}: {e}")
            break
    print(f"  Cached {len(USER_CACHE)} users.")

def get_user_details(user_id):
    """
    Fetch user details by user ID. Checks cache first.
    """
    if user_id in USER_CACHE:
        return USER_CACHE[user_id]

    try:
        params = {
            'filter[0][attribute]': 'id',
            'filter[0][operator]': '=',
            'filter[0][value]': user_id,
            'limit': 1
        }
        res = make_request("GET", "/users", params=params)
        data = res.json()
        users = data.get('response', [])
        if users:
            USER_CACHE[user_id] = users[0]
            return users[0]
    except Exception as e:
        print(f"  Warning: Failed to fetch user {user_id}: {e}")
    return {}

def get_user_name(user_id):
    """Get a formatted name for a user ID."""
    user = get_user_details(user_id)
    if user:
        first = user.get('first_name', '')
        last = user.get('last_name', '')
        return f"{first} {last}".strip() or f"User {user_id}"
    return f"User {user_id}"

# ================================
# WORK ORDER (JOB) FETCHING
# ================================

def get_all_jobs(limit=100, max_pages=1000):
    """
    Generator that yields jobs (work orders) page by page.
    """
    page = 1
    while page <= max_pages:
        try:
            # Include assignments relation for member data
            params = {
                'limit': limit,
                'page': page,
                'sort_by': 'created_at',
                'sort_dir': 'desc',
                'rel[]': 'assignments'
            }
            res = make_request("GET", "/jobs", params=params)
            data = res.json()
            jobs = data.get('response', [])
            
            if not jobs:
                break
                
            for job in jobs:
                yield job
            
            page += 1
            time.sleep(0.05)
            
        except Exception as e:
            print(f"Error fetching jobs page {page}: {e}")
            break

def get_job_by_id(job_id):
    """Fetch a single job by ID with assignments."""
    try:
        params = {
            'filter[0][attribute]': 'id',
            'filter[0][operator]': '=',
            'filter[0][value]': job_id,
            'rel[]': 'assignments',
            'limit': 1
        }
        res = make_request("GET", "/jobs", params=params)
        jobs = res.json().get('response', [])
        return jobs[0] if jobs else None
    except Exception as e:
        print(f"Error fetching job {job_id}: {e}")
        return None

def get_job_assigned_members(job):
    """
    Extract assigned member names from a job object.
    Returns a list of member name strings.
    """
    member_names = []
    assignments = job.get('assignments', [])
    
    for asn in assignments:
        user_id = asn.get('user_id')
        if user_id:
            name = get_user_name(user_id)
            member_names.append(name)
    
    return member_names

# ================================
# INVOICE FETCHING
# ================================

def get_all_invoices(limit=100, max_pages=1000):
    """
    Generator that yields invoices page by page.
    """
    page = 1
    while page <= max_pages:
        try:
            res = make_request("GET", f"/invoices?limit={limit}&page={page}")
            data = res.json()
            invoices = data.get('response', [])
            
            if not invoices:
                break
                
            for inv in invoices:
                yield inv
            
            page += 1
            time.sleep(0.05)
            
        except Exception as e:
            print(f"Error fetching invoices page {page}: {e}")
            break

def get_invoices_by_job_id(job_id):
    """
    Fetch all invoices linked to a specific job.
    """
    try:
        params = {
            'filter[0][attribute]': 'job_id',
            'filter[0][operator]': '=',
            'filter[0][value]': job_id,
            'limit': 100
        }
        res = make_request("GET", "/invoices", params=params)
        data = res.json()
        return data.get('response', [])
    except Exception as e:
        print(f"Error fetching invoices for job {job_id}: {e}")
        return []

# ================================
# ESTIMATE FETCHING
# ================================

def get_all_estimates(limit=100, max_pages=1000):
    """
    Generator that yields estimates page by page.
    """
    page = 1
    while page <= max_pages:
        try:
            res = make_request("GET", f"/estimates?limit={limit}&page={page}")
            data = res.json()
            estimates = data.get('response', [])
            
            if not estimates:
                break
                
            for est in estimates:
                yield est
            
            page += 1
            time.sleep(0.05)
            
        except Exception as e:
            print(f"Error fetching estimates page {page}: {e}")
            break

def get_estimates_by_job_id(job_id):
    """
    Fetch all estimates linked to a specific job.
    """
    try:
        params = {
            'filter[0][attribute]': 'job_id',
            'filter[0][operator]': '=',
            'filter[0][value]': job_id,
            'limit': 100
        }
        res = make_request("GET", "/estimates", params=params)
        data = res.json()
        return data.get('response', [])
    except Exception as e:
        print(f"Error fetching estimates for job {job_id}: {e}")
        return []

def estimate_has_invoice(estimate):
    """
    Check if an estimate has been converted to an invoice.
    This is our method to determine if an estimate is "accepted".
    
    We look for:
    1. estimate.invoice_id field
    2. estimate.converted_to_invoice flag
    3. Or any invoice that references this estimate
    """
    # Check for direct invoice reference
    if estimate.get('invoice_id'):
        return True
    
    # Check for converted flag (some APIs have this)
    if estimate.get('converted_to_invoice'):
        return True
    
    # Check status - if status indicates conversion
    # (This is a fallback, the primary check is invoice_id)
    status = estimate.get('status')
    if status and isinstance(status, int) and status >= 4:  # Assuming 4+ means converted
        return True
        
    return False

# ================================
# HELPER FUNCTIONS
# ================================

DISPATCH_FEES = [119.00, 270.00, 107.10]

def is_dispatch_fee(amount):
    """Check if an amount is a dispatch fee."""
    if amount is None:
        return False
    return round(float(amount), 2) in DISPATCH_FEES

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

from datetime import datetime

if __name__ == "__main__":
    # Quick test
    prefetch_users()
    print("\nTesting job fetch (first 3):")
    for i, job in enumerate(get_all_jobs(limit=3)):
        print(f"  Job {job.get('id')}: {job.get('job_type')} - Customer ID: {job.get('customer', {}).get('id', 'Unknown')}")
        if i >= 2:
            break
    print("\nAPI module ready.")

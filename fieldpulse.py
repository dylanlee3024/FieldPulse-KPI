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
    # Retry 5 times with exponential backoff (1s, 2s, 4s...)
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
    prevents 'hanging' by enforcing a timeout.
    """
    url = f"{BASE_URL}{endpoint}" if not endpoint.startswith("http") else endpoint
    # Default timeout of 20 seconds to prevent indefinite stalling
    kwargs.setdefault('timeout', 20) 
    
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
            res = requests.get(f"{BASE_URL}/users?limit=100&page={page}", headers=HEADERS)
            res.raise_for_status()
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

    # Fallback to single fetch if not in cache (e.g. new user added during run?)
    try:
        params = {
            'filter[0][attribute]': 'id',
            'filter[0][operator]': '=',
            'filter[0][value]': user_id,
            'limit': 1
        }
        res = requests.get(f"{BASE_URL}/users", headers=HEADERS, params=params)
        res.raise_for_status()
        data = res.json()
        users = data.get('response', [])
        if users:
            USER_CACHE[user_id] = users[0]
            return users[0]
    except Exception as e:
        print(f"  Warning: Failed to fetch user {user_id}: {e}")
    return {}

def get_job_assignments(job_id):
    """
    Fetch assignments for a job and resolve member names.
    Returns a list of member dicts with 'name' key.
    """
    if job_id in JOB_CACHE:
        return JOB_CACHE[job_id]

    try:
        # 1. Fetch job with assignments via list filter
        params = {
            'filter[0][attribute]': 'id',
            'filter[0][operator]': '=',
            'filter[0][value]': job_id,
            'rel[]': 'assignments',
            'limit': 1
        }
        res = make_request("GET", "/jobs", params=params)
        jobs = res.json().get('response', [])
        
        assigned_members = []
        
        if jobs:
            job = jobs[0]
            assignments = job.get('assignments', [])
            for asn in assignments:
                user_id = asn.get('user_id')
                if user_id:
                    user = get_user_details(user_id)
                    if user:
                        first = user.get('first_name', '')
                        last = user.get('last_name', '')
                        full_name = f"{first} {last}".strip() or user.get('name') or f"User {user_id}"
                        user['name'] = full_name
                        assigned_members.append(user)
        
        JOB_CACHE[job_id] = assigned_members
        return assigned_members

    except Exception as e:
        print(f"  Warning: Failed to fetch assignments for job {job_id}: {e}")
        return []

def get_job_basic_details(job_id):
    """
    Fetch basic job details (like Work Order #) using standard endpoint
    if needed.
    """
    try:
        url = f"{BASE_URL}/jobs/{job_id}"
        res = requests.get(url, headers=HEADERS)
        if res.status_code == 200:
            return res.json().get('response', {})
    except:
        pass
    return {}

def get_all_invoices(limit=100, max_pages=1000):
    """
    Generator that yields invoices page by page.
    """
    page = 1
    while page <= max_pages:
        url = f"{BASE_URL}/invoices?limit={limit}&page={page}"
        try:
            res = requests.get(url, headers=HEADERS)
            res.raise_for_status()
            data = res.json()
            invoices = data.get('response', [])
            
            if not invoices:
                break
                
            for inv in invoices:
                yield inv
            
            page += 1
            # Rate limiting safety
            time.sleep(0.05) 
            
        except Exception as e:
            print(f"Error fetching invoices page {page}: {e}")
            break

def get_all_estimates(limit=100, max_pages=1000):
    """
    Generator that yields estimates page by page.
    """
    page = 1
    while page <= max_pages:
        url = f"{BASE_URL}/estimates?limit={limit}&page={page}"
        try:
            res = requests.get(url, headers=HEADERS)
            res.raise_for_status()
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

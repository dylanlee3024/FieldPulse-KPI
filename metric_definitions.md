# FieldPulse Metric Calculation Reference

This document details the exact logic used to calculate metrics on the dashboard. Use this guide to manually verify numbers against the raw data.

## 1. Core Definitions

### Dispatch Fee Invoices
The system identifies an invoice as a "Dispatch Fee" (Estimate Opportunity) if the `total_amount` matches one of these exact values:
*   **$119.00** (Standard Zone 1)
*   **$270.00** (Standard Zone 2 / Emergency)
*   **$107.10** (Discounted)

### $0 Invoices
*   **Definition:** Any invoice where `total_amount == 0`.
*   **Treatment:** Counts as **1 Opportunity** (Loss). Never counts as a Win (Conversion = 0).

### Conversion Criteria
An invoice counts as a "Win" (Standalone) if:
1.  **Status:** Paid, Partially Paid, OR Unpaid (As per your request).
2.  **Value:** `total_amount > 0`.
3.  **Type:** It is NOT a Dispatch Fee (Dispatch Fees are only wins if linked, see below).

---

## 2. The Hybrid Attribution Logic (Linking)

This is the most critical part of the calculation. It determines how a "Sales Cycle" (Dispatch -> Work) is counted.

**Configuration Used for this Guide:**
*   **Window:** 90 Days (3 Months).
*   **Matching:** By Customer Name.

### Step-by-Step Logic
For every **Dispatch Fee Invoice** (Invoice A) found in the database:
1.  The system looks ahead in time (up to 90 days) for a **Work Invoice** (Invoice B) belonging to the same `customer_name`.
2.  **Condition:** Invoice B must be `> $0` and NOT be another Dispatch Fee.

#### Scenario A: Same User (e.g., Chris dispatched, Chris did work)
*   **Invoice A (Dispatch):**
    *   **Opportunity:** 1
    *   **Conversion:** 1 (Because it linked to work)
    *   **Attribution:** Credited to Chris on the date of Invoice A.
*   **Invoice B (Work):**
    *   **Opportunity:** 0 (Marked as "Member Secondary" - excluded to avoid double counting).
    *   **Conversion:** 0 (Excluded).
    *   **Revenue:** Included in Chris's total revenue.
*   **Net Result:** 1 Opp / 1 Win.

#### Scenario B: Different Users (e.g., Chris dispatched, Aiden did work)
*   **Invoice A (Dispatch) - Chris:**
    *   **Opportunity:** 1
    *   **Conversion:** 1 (Because it linked to work)
    *   **Attribution:** Credited to Chris on the date of Invoice A.
*   **Invoice B (Work) - Aiden:**
    *   **Opportunity:** 1 (Standard Job Opportunity).
    *   **Conversion:** 1 (Standard Job Win).
    *   **Attribution:** Credited to Aiden on the date of Invoice B.
*   **Net Result:** 2 Opps / 2 Wins. (Reflects two successful actions: Sale + Execution).

#### Scenario C: Unlinked Dispatch (Lost Lead)
*   **Invoice A (Dispatch):**
    *   **Opportunity:** 1
    *   **Conversion:** 0
*   **Net Result:** 1 Opp / 0 Wins (0%).

---

## 3. Metric Formulas

To verify the numbers in the "Previous Month" Bar Graph tooltips:

### A. Conversion Rate (%)
```text
(Converted Invoices / Total Opportunities) * 100
```
*   **Total Opportunities:** Sum of:
    *   All Dispatch Fees
    *   All Standalone Work Invoices (that are NOT "Member Secondary")
    *   All $0 Invoices
*   **Converted Invoices:** Sum of:
    *   Linked Dispatch Fees
    *   Standalone Work Invoices (> $0, Paid/Unpaid, Not Secondary)

### B. Average Sale ($)
```text
Total Revenue / Converted Invoices
```
*   **Total Revenue:** Sum of `amount_paid` from ALL invoices (Dispatch + Work + Secondary). *Note: Even if a job is "Secondary" and doesn't count as a Conversion, its revenue IS included in the professional's total.*
*   **Converted Invoices:** Same as above.

### C. Revenue Per Lead ($)
```text
Total Revenue / Total Opportunities
```
*   Measures the average value of every "At Bat".
*   If you include $0 invoices, this number will go DOWN (denominator increases).

---

## 4. Manual Verification Example

**Data:**
1.  **Nov 1:** Chris - Dispatch Fee ($119). (Links to Dec 1).
2.  **Nov 15:** Chris - $0 Invoice (Site Visit).
3.  **Dec 1:** Chris - Work Invoice ($1,000). (Linked to Nov 1).

**Calculations (For November Bar):**
*   **Item 1 (Dispatch):** Is it Linked? Yes.
    *   Opp: 1
    *   Conv: 1
    *   Rev: $119
*   **Item 2 ($0 Inv):**
    *   Opp: 1
    *   Conv: 0
    *   Rev: $0
*   **Item 3 (Work):** Date is Dec, so it falls in Dec bucket. BUT wait:
    *   It is linked to a SAME USER dispatch.
    *   It is marked "Member Secondary".
    *   It effectively "disappears" from Opportunity/Conversion counts.
    *   **Revenue:** The $1,000 revenue is credited. *Where?* Dashboard aggregates by `invoiced_date`. So the $1,000 shows on Dec 1st.
    *   *Correction on Attribution Date for Revenue:* In the bar chart, revenue sums `amount_paid` for invoices *dating to that period*. So Chris shows $1,000 revenue in December, but 0 Ops/0 Conv in December (if this was his only job).

**November Stats:**
*   **Opps:** 2 (Dispatch + $0 Visit)
*   **Convs:** 1 (The Dispatch)
*   **Rate:** 50%
*   **Revenue:** $119

**December Stats:**
*   **Opps:** 0 (The Work inv is Secondary)
*   **Convs:** 0
*   **Rate:** 0% (or N/A)
*   **Revenue:** $1,000

**"Company Average" (Global):**
*   Uses **Strict Logic** always.
*   Item 3 ($1,000) is always Secondary.
*   Result is same as Same-User logic above.

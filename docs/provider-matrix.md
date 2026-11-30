# Provider matrix: how each bank or app lets you export your own transactions

The app imports **statement files you download yourself**. It never logs in to a bank or app,
never stores credentials, and never shows anything as "connected" (handoff section 1).

**Status rules.** *Verified* means the provider's own official page, read on the date shown,
says it explicitly; the quoted words are from that page. *Unverified* means we could not read
an official page that says it. Search-engine summaries and blogs never count. Menus change:
check again before relying on a detail.

Last checked: **2026-11-30**. Many Indian banks now use `.bank.in` web addresses (an RBI
requirement); the old addresses redirect there.

## Summary

| Provider | Kind | Export offered (official page) | File types | Works with our import today | Status |
|---|---|---|---|---|---|
| HDFC Bank | Bank | NetBanking and app: download or email | PDF, Excel, Text, Delimited, MSMoney | CSV-like "Delimited" may fit `generic_indian_bank_v1`; needs a real sample | **Verified** |
| ICICI Bank | Bank | Net Banking: View Detailed Statement, last 4 years | Savings account formats not stated on the page | Unknown until a sample is seen | **Verified** (path, 4 years); formats unverified |
| Kotak Mahindra Bank | Bank | Net Banking: yearly statements | CSV (yearly); 18-month statements; emailed statement for any period | Likely, CSV; needs a real sample | **Verified** |
| State Bank of India | Bank | Not confirmed | Not confirmed | Unknown | **Unverified**: official site unreachable from our environment on 2026-11-30 |
| Bank of Baroda | Bank | bob World Internet: "Generate account statements" | Not stated on the page | Unknown | **Verified** (feature exists); formats unverified |
| Google Pay | UPI app | "Get a PDF or e-statement" of transaction history | PDF | No (PDF is not imported) | **Verified** |
| Paytm | UPI app | Balance & History > Download, sent by email | PDF or Excel | Excel must be saved as CSV first; no profile yet | **Verified** |
| BHIM | UPI app | FAQ: "You can check your transaction history on UPI" | Not stated | Unknown | **Unverified** (no export described on the page) |
| PhonePe | UPI app | A help page titled "How do I get a statement of my payments on PhonePe?" exists | Not confirmed | Unknown | **Unverified**: help page unreachable from our environment |

**What this means for the beta:** bank statements are the source of truth. UPI apps only list
payments made through that app; bank statements contain all of them. Import bank CSVs.

## Details per provider

### HDFC Bank (verified)
Source: <https://www.hdfc.bank.in/need-help/net-banking-faqs> and
<https://www.hdfc.bank.in/need-help/mobile-banking-faqs>, checked 2026-11-30.
- Path: "Click on 'Get Statement' (on the home screen) > Select the specific account > Select the
  time period > Download or Email", or "'Accounts' > Select the specific account > 'Account
  Statement' > Select the time period > Download or Email".
- Formats: "Account statements are available in 5 different formats for Download- PDF, Excel,
  Text, Delimited and MSMoney. However, you can get the statement via email only in PDF format."
- Password: the downloaded statement "is password protected"; "The password is your Customer ID
  (CustID)", noted "only when you select the format as PDF".
- App: "Login to the HDFC Bank App > Click on 'Statements' > Select 'Download' or 'Email'."
  Over 5 years: "choosing the 'Email statement' option".
- Credit cards (separate): "36 months of Credit Card statements in PDF, XLS, and CSV formats".
- For us: choose **Delimited** (or Excel, then save as CSV). A redacted sample is needed to verify
  the column names before marking a profile verified.

### ICICI Bank (path verified, file type unverified)
Source: <https://www.icici.bank.in/personal-banking/accounts/savings-account/statements>,
checked 2026-11-30.
- Path: "Log in to Net Banking", "Go to Bank Accounts > e-Statements > View Detailed Statement",
  "Select your desired date range and download", "View up to the last 4 years of statements".
- The page names "PDF or Excel" for credit card and home loan statements, but not for savings
  account statements.

### Kotak Mahindra Bank (verified)
Source: <https://www.kotak.bank.in/en/digital-banking/ways-to-bank/net-banking/services-offered.html>
and <https://www.kotak.bank.in/en/help-center/digital-banking/netbanking/services/q5.html>,
checked 2026-11-30.
- "Download Yearly Statements (CSV format) for Last & Current Financial Year as well as Last &
  Current Calendar Year"; path "Banking> Savings/Current Account> View/ Download Account
  Statement".
- "View / download your last 18 months' statements" (More > Statement > View Statement).
- "Request for Account Statement for any period either on your preferred email ID (free of cost)".

### State Bank of India (unverified)
The official sites (`onlinesbi.sbi`, `sbi.bank.in`) did not answer from our environment on
2026-11-30. Nothing about SBI exports is claimed here. To do: check again.

### Bank of Baroda (feature verified, file type unverified)
Source: <https://bankofbaroda.bank.in/digital-products/instant-banking/bob-world-internet-banking>,
checked 2026-11-30. The page lists "Generate account statements" and a "consolidated view of
account statement" in bob World Internet. It does not name file types.

### Google Pay (verified)
Source: <https://support.google.com/pay/india/answer/7430307?hl=en>, checked 2026-11-30.
- "Get a PDF or e-statement of Google Pay transaction history": "Tap See transaction history",
  "At the top right of the search bar, tap More Get Statement", "Select the statement period."
- Filters: "only available for this month, 30 and 90 days".
- PDF only, so it cannot be imported; use the bank statement instead.

### Paytm (verified)
Source: <https://paytm.com/support/upi/how-to-check-upi-transaction-history-on-paytm>, checked
2026-11-30.
- "Open the Paytm App and go to 'Balance & History'", "Tap on the 'Download' option", period
  "last 1 month, 3 months, 6 months, 1 year, custom date range, or financial year", "Choose the
  file format (PDF or Excel)", "The transaction statement will be sent to your registered email
  address."

### BHIM (unverified for export)
Source read: <https://www.bhimupi.org.in/faq-s.html>, checked 2026-11-30. It says "You can check
your transaction history on UPI" but describes no download or file type.

### PhonePe (unverified)
A PhonePe help page titled "How do I get a statement of my payments on PhonePe?" exists on
`cms.phonepe.com`, but it did not load from our environment on 2026-11-30, so no steps or file
types are claimed.

## Account Aggregator (AA): relevant later, not for the beta

Source: RBI, *Master Direction - Non-Banking Financial Company - Account Aggregator (Reserve Bank)
Directions, 2016 (Updated as on September 06, 2024)*,
<https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=10598>, checked 2026-11-30.
- "Account Aggregator shall provide services to a customer based on the customer's explicit
  consent."
- "No financial information of the customer accessed by the Account Aggregator from the financial
  information providers shall reside with the Account Aggregator."
- "User authentication credentials of customers relating to accounts with various financial
  information providers shall not be accessed by the Account Aggregator."

Our assessment, not a quote: receiving AA data means joining the AA network as a regulated
"financial information user", which a two-person private app cannot do. Statement files stay the
data path. Revisit only if the app ever becomes a regulated product.

## Terms that matter
- Statements are for the account holder's own use. Each of us imports only our own statements.
- PDF statements may be password protected (HDFC: the Customer ID). We do not import PDFs.
- Excel exports must be saved as CSV before importing (Excel > File > Save As > CSV UTF-8).

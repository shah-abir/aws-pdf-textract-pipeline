# AWS PDF Textract Pipeline

A serverless pipeline that automatically extracts structured data from PDF documents using Amazon S3, AWS Lambda, and Amazon Textract. Upload a PDF, get back structured JSON — form fields, tables, and text — in about 30 seconds.

![Architecture Diagram](assets/architecture-diagram.png)

## What It Does

1. You upload a PDF to an S3 bucket
2. S3 automatically triggers a Lambda function
3. Lambda sends the PDF to Amazon Textract for OCR analysis
4. Textract extracts text, form fields (key-value pairs), and tables
5. Lambda normalizes the raw output into clean, structured JSON
6. Both raw and normalized JSON are saved back to S3

**No servers to manage. No infrastructure to maintain. Pay only for what you process.**

## AWS Services Used

| Service | Role | Free Tier |
|---------|------|-----------|
| **Amazon S3** | Stores PDFs and JSON output | 5 GB storage, 20K GET, 2K PUT/month |
| **AWS Lambda** | Runs the extraction and normalization code | 1M requests, 400K GB-seconds/month |
| **Amazon Textract** | OCR — extracts text, forms, tables from PDFs | 1,000 pages/month (first 3 months) |
| **CloudWatch** | Logs and monitoring | 5 GB log ingestion/month |
| **IAM** | Security and permissions | Always free |

**Estimated cost for small-scale use** (100 documents/month, ~2 pages each): **Under $5/month** after free tier.

---

## Prerequisites

- An AWS account
- AWS Management Console access
- A PDF document to test with (any invoice, form, or report)

No local tools or CLI required — everything is done through the AWS Console.

---

## Setup Guide

> **Important:** Pick **one AWS region** and use it for everything. All services must be in the same region. This guide uses `us-east-1` (N. Virginia), but any region that supports Textract will work.

### Step 1 — Create the S3 Bucket

This bucket stores your PDFs and the extracted JSON output.

1. Go to **AWS Console** → **S3** → **Create bucket**
2. **Bucket name:** Choose a unique name (e.g., `my-pdf-textract-pipeline-2026`)
   > S3 bucket names are globally unique. If the name is taken, add a suffix.
3. **Region:** Select your chosen region (e.g., `us-east-1`)
4. Leave all other settings as default → **Create bucket**

**Create three folders inside the bucket:**

1. Open your new bucket → **Create folder** → name: `incoming` → Create
2. **Create folder** → name: `textract-raw` → Create
3. **Create folder** → name: `normalized` → Create

Your bucket should now have:
```
your-bucket-name/
├── incoming/        ← PDFs go here
├── textract-raw/    ← Raw Textract output lands here
└── normalized/      ← Structured JSON lands here
```

### Step 2 — Create the IAM Role for Lambda

The Lambda function needs permission to call Textract, read/write S3, and write logs.

1. Go to **IAM** → **Roles** → **Create role**
2. **Trusted entity type:** AWS service
3. **Use case:** Lambda
4. Click **Next**
5. Search and attach these **three policies** (check the box for each):

   | Policy Name | Why It's Needed |
   |------------|-----------------|
   | `AmazonTextractFullAccess` | Call Textract APIs to start and retrieve OCR jobs |
   | `AmazonS3FullAccess` | Read PDFs from S3 and write JSON output back |
   | `AWSLambdaBasicExecutionRole` | Write execution logs to CloudWatch |

6. Click **Next**
7. **Role name:** `pdf-textract-pipeline-role`
8. Click **Create role**

> **Why all three?** Most tutorials only mention Textract permissions. If you skip `AmazonS3FullAccess`, the Lambda will run Textract successfully but then **fail silently** when trying to save results. If you skip `AWSLambdaBasicExecutionRole`, you'll have no logs to debug with. See [`iam-policies/required-policies.md`](iam-policies/required-policies.md) for details.

### Step 3 — Create the Lambda Function

1. Go to **Lambda** → **Create function**
2. **Function name:** `pdf-textract-processor`
3. **Runtime:** Python 3.12
4. **Architecture:** x86_64
5. Expand **"Change default execution role"**:
   - Select **"Use an existing role"**
   - Choose: `pdf-textract-pipeline-role` (the role you just created)
6. Click **Create function**

### Step 4 — Configure the Lambda Function

**A. Set the timeout** (critical — default 3 seconds is far too short):

1. **Configuration** tab → **General configuration** → **Edit**
2. **Timeout:** 3 minutes 0 seconds
3. **Memory:** 256 MB
4. Click **Save**

> Textract takes 10–30 seconds for a 1–3 page PDF. The polling loop needs time to check repeatedly. 3 minutes gives plenty of headroom.

**B. Set environment variables:**

1. **Configuration** tab → **Environment variables** → **Edit**
2. Add these three variables:

   | Key | Value | Purpose |
   |-----|-------|---------|
   | `OUTPUT_BUCKET` | `your-bucket-name` | Where to save JSON output |
   | `RAW_OUTPUT_PREFIX` | `textract-raw/` | Folder for raw Textract JSON |
   | `NORMALIZED_PREFIX` | `normalized/` | Folder for structured JSON |

3. Click **Save**

**C. Deploy the code:**

1. Go to the **Code** tab
2. Open `lambda_function.py` in the code editor
3. **Select all** → **Delete** → **Paste** the contents of [`lambda_function.py`](lambda_function.py) from this repo
4. Click **Deploy**

### Step 5 — Add the S3 Trigger

This is the automation step — tells S3 to invoke your Lambda whenever a PDF is uploaded.

1. In your Lambda function, click **Add trigger**
2. Select source: **S3**
3. Configure:
   - **Bucket:** your S3 bucket
   - **Event types:** All object create events (`s3:ObjectCreated:*`)
   - **Prefix:** `incoming/`
   - **Suffix:** `.pdf`
4. Check the **acknowledgment box** ("I acknowledge that using the same S3 bucket...")
5. Click **Add**

> **The prefix and suffix filters are critical.** Without them, the Lambda triggers on *every* file upload — including the JSON files it writes. This creates an infinite loop. The filters ensure it only triggers on PDF files in the `incoming/` folder.

### Step 6 — Test It

1. Go to **S3** → your bucket → `incoming/`
2. Click **Upload** → choose any PDF (an invoice, a form, a report)
3. Click **Upload**
4. **Wait 30–40 seconds**
5. Check these folders:
   - `textract-raw/` → should contain `{filename}.json` (raw Textract blocks)
   - `normalized/` → should contain `{filename}.json` (structured data)

**To verify in CloudWatch:**
1. Go to **Lambda** → your function → **Monitor** tab → **View CloudWatch Logs**
2. Click the most recent log stream
3. You should see:
   ```
   Processing: s3://your-bucket/incoming/your-file.pdf
   Textract job started: abc123...
   Status: IN_PROGRESS, waiting 5s...
   Textract job succeeded
   Saved raw Textract output → s3://your-bucket/textract-raw/your-file.json
   Saved normalized output → s3://your-bucket/normalized/your-file.json
   Pages: 2 | Form fields: 12 | Tables: 1 | Lines: 35
   ```

---

## Understanding the Output

### Raw Textract Output (`textract-raw/`)

This is the complete Textract response — hundreds of "blocks" representing every element Textract detected. Each block has a type:

| Block Type | What It Represents |
|-----------|-------------------|
| `PAGE` | A page in the document |
| `LINE` | A line of text |
| `WORD` | An individual word |
| `KEY_VALUE_SET` | A form field (label → value pair) |
| `TABLE` | A detected table |
| `CELL` | A cell within a table |
| `SELECTION_ELEMENT` | A checkbox (selected/not selected) |

See [`sample-output/raw-textract-output.json`](sample-output/raw-textract-output.json) for an example.

### Normalized Output (`normalized/`)

This is the clean, structured version — ready for your application or database. The Lambda parses the raw blocks and organizes them into:

```json
{
  "metadata": {
    "source_file": "incoming/invoice.pdf",
    "page_count": 2,
    "total_blocks": 342
  },
  "form_fields": {
    "Invoice Number": "INV-2026-0042",
    "Date": "January 15, 2026",
    "Total": "$4,627.19"
  },
  "tables": [
    {
      "title": "Line Items",
      "headers": ["Description", "Qty", "Unit Price", "Amount"],
      "rows": [
        {"Description": "Web Development", "Qty": "40", "Unit Price": "$75.00", "Amount": "$3,000.00"}
      ]
    }
  ],
  "text": {
    "by_page": { "1": ["Line 1...", "Line 2..."], "2": ["..."] },
    "full_text": ["All lines concatenated across pages"]
  },
  "summary": {
    "total_form_fields": 15,
    "total_tables": 1,
    "total_lines": 35
  }
}
```

See [`sample-output/normalized-output.json`](sample-output/normalized-output.json) for a full example.

---

## Common Pitfalls

These are real issues that most tutorials don't mention. Each one will silently break your pipeline.

| Pitfall | What Happens | Solution |
|---------|-------------|----------|
| **No prefix/suffix filter on S3 trigger** | Infinite loop — Lambda triggers itself when writing JSON | Add `incoming/` prefix and `.pdf` suffix filters |
| **Special characters in filenames** | `#`, spaces, apostrophes cause `NoSuchKey` errors | Use `urllib.parse.unquote_plus()` to decode the S3 key |
| **Lambda timeout too short** | Function times out before Textract finishes | Set timeout to **3 minutes** minimum |
| **Missing S3 permissions on Lambda role** | Textract runs but results can't be saved | Attach `AmazonS3FullAccess` to the role |
| **S3 and Lambda in different regions** | Textract can't find the PDF | Keep all services in the same region |
| **No CloudWatch logging permission** | Errors happen but you can't see them | Attach `AWSLambdaBasicExecutionRole` |

For detailed solutions to each issue, see [**troubleshooting.md**](troubleshooting.md).

---

## Project Structure

```
aws-pdf-textract-pipeline/
├── README.md                              # This guide
├── lambda_function.py                     # Lambda code (paste into AWS Console)
├── assets/
│   └── architecture-diagram.png           # Pipeline architecture diagram
├── sample-output/
│   ├── raw-textract-output.json           # Example raw Textract response
│   └── normalized-output.json             # Example normalized output
├── iam-policies/
│   ├── lambda-trust-policy.json           # IAM trust policy for Lambda role
│   └── required-policies.md              # Which policies to attach and why
├── troubleshooting.md                     # Common issues and solutions
├── .gitignore
└── LICENSE
```

---

## How It Works — Technical Details

### Why Async Textract + Polling?

Textract has two modes:
- **Synchronous** (`AnalyzeDocument`): Returns results immediately, but only works for single-page documents
- **Asynchronous** (`StartDocumentAnalysis`): Works for multi-page PDFs, returns a job ID, requires polling

This pipeline uses the async mode so it works with any PDF regardless of page count. The Lambda polls `GetDocumentAnalysis` every 5 seconds until Textract reports completion.

### Why One Lambda Instead of Two?

Many tutorials use two Lambda functions with SNS in between:
```
Lambda A → Textract → SNS notification → Lambda B
```

This pipeline simplifies to one Lambda that does everything:
```
Lambda → Textract (start + poll + collect) → save output
```

For 1–5 page documents, Textract completes well within Lambda's 15-minute maximum timeout. The single-Lambda approach eliminates the need for SNS, a second Lambda, and the IAM role that allows Textract to publish to SNS.

### URL Decoding — The Hidden Gotcha

When S3 sends event notifications to Lambda, the file key is URL-encoded:
- `RO #53615.pdf` becomes `RO+%2353615.pdf`

Without `urllib.parse.unquote_plus()`, the Lambda tries to read a file with the encoded name, which doesn't exist. This one line prevents failures for any filename with spaces, `#`, or other special characters.

---

## Next Steps

Once this pipeline is working, you can extend it:

- **Database integration:** Load the normalized JSON into PostgreSQL, DynamoDB, or any database
- **Domain-specific parsing:** Customize the normalization logic for your specific document types (invoices, medical forms, legal documents, etc.)
- **Automated ingestion:** Build a file watcher that automatically uploads PDFs to S3 from a local machine
- **Production hardening:** Add Dead Letter Queues (SQS) for failed processing, scope IAM policies to least-privilege, add CloudWatch alarms

---

## Cost Estimate

| Service | Unit Cost | 100 docs/month (2 pages each) |
|---------|-----------|-------------------------------|
| S3 storage | $0.023/GB | ~$0.01 |
| Lambda | $0.20 per 1M requests | ~$0.01 |
| Textract | $0.015/page (forms + tables) | ~$3.00 |
| **Total** | | **~$3/month** |

Most usage falls well within the AWS Free Tier for the first 12 months.

---

## License

MIT — See [LICENSE](LICENSE).

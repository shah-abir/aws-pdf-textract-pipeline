# IAM Policies — What to Attach and Why

When you create the Lambda execution role, you need to attach **three AWS managed policies**. Here's exactly what each one does and why it's required.

---

## Required Managed Policies

### 1. `AmazonTextractFullAccess`

**Why:** The Lambda function calls `StartDocumentAnalysis` and `GetDocumentAnalysis` on the Textract API. Without this policy, you'll get `AccessDeniedException` when the Lambda tries to start the OCR job.

**How to attach:**
1. Go to **IAM** → **Roles** → select your Lambda role
2. Click **Add permissions** → **Attach policies**
3. Search for `AmazonTextractFullAccess`
4. Check the box and click **Attach policies**

**What it allows:**
- `textract:StartDocumentAnalysis`
- `textract:GetDocumentAnalysis`
- `textract:AnalyzeDocument`
- Other Textract API actions

---

### 2. `AmazonS3FullAccess`

**Why:** The Lambda needs to:
- **Read** the uploaded PDF from the `incoming/` prefix
- **Write** JSON output files to `textract-raw/` and `normalized/` prefixes

Without this, Textract can start but the Lambda can't save results back to S3.

**How to attach:**
Same steps as above, search for `AmazonS3FullAccess`.

**What it allows:**
- `s3:GetObject` (read PDFs)
- `s3:PutObject` (write JSON)
- Other S3 actions

> **Production note:** For production, replace this with a custom policy scoped to your specific bucket:
> ```json
> {
>   "Version": "2012-10-17",
>   "Statement": [
>     {
>       "Effect": "Allow",
>       "Action": ["s3:GetObject", "s3:PutObject"],
>       "Resource": "arn:aws:s3:::YOUR-BUCKET-NAME/*"
>     }
>   ]
> }
> ```

---

### 3. `AWSLambdaBasicExecutionRole`

**Why:** This allows the Lambda to write logs to CloudWatch. Without this, you'll have no visibility into what the Lambda is doing — no logs, no error messages, nothing.

**How to attach:**
This is usually auto-attached when you create a Lambda function through the console and let it create a new role. If you're creating the role manually, attach it the same way.

**What it allows:**
- `logs:CreateLogGroup`
- `logs:CreateLogStream`
- `logs:PutLogEvents`

---

## Role Summary

| Policy | Purpose | Required? |
|--------|---------|-----------|
| `AmazonTextractFullAccess` | Call Textract APIs | Yes |
| `AmazonS3FullAccess` | Read PDFs, write JSON | Yes |
| `AWSLambdaBasicExecutionRole` | Write CloudWatch logs | Yes |

## Trust Policy

The role also needs a **trust policy** that allows the Lambda service to assume it. See [`lambda-trust-policy.json`](lambda-trust-policy.json) for the exact JSON. This is set automatically when you select "AWS Service → Lambda" during role creation in the console.

## Common Mistake

Many tutorials only mention Textract permissions. If you forget `AmazonS3FullAccess`, the Lambda will successfully call Textract but then **fail silently** when trying to save the JSON output — the error only appears in CloudWatch logs (if you even have logging permissions).

# Troubleshooting Guide

Common issues you'll encounter when building this pipeline, and how to fix them. These are problems that most tutorials don't mention.

---

## 1. Infinite Loop — Lambda Triggers Itself

**Symptom:** Lambda runs endlessly, your AWS bill spikes, CloudWatch fills with logs.

**Cause:** The S3 event notification triggers on *all* file uploads to the bucket — including when the Lambda writes JSON output back to the same bucket. This creates a cycle: upload → Lambda → write JSON → triggers Lambda → write JSON → triggers Lambda...

**Fix:** Always add **prefix** and **suffix** filters to the S3 trigger:
- **Prefix:** `incoming/` (only trigger on files in this folder)
- **Suffix:** `.pdf` (only trigger on PDF files)

This ensures JSON files written to `textract-raw/` and `normalized/` don't re-trigger the Lambda.

**How to verify:** In the Lambda console → Triggers section, click on the S3 trigger and confirm it shows the prefix and suffix filters.

---

## 2. Filenames with Special Characters Break the Pipeline

**Symptom:** Lambda is triggered but crashes with `NoSuchKey` or `InvalidParameterValue`. The PDF exists in S3 but Lambda can't find it.

**Cause:** When S3 sends the event notification to Lambda, the file key is **URL-encoded**:
- Spaces become `+` or `%20`
- `#` becomes `%23`
- `'` (apostrophe) becomes `%27`

If your code reads the key directly without decoding, it tries to find a file called `RO+%2353615.pdf` instead of `RO #53615.pdf`.

**Fix:** Add URL decoding when reading the key from the event:

```python
import urllib.parse

key = urllib.parse.unquote_plus(record['s3']['object']['key'])
```

`unquote_plus` handles both `%XX` encoding and `+` for spaces.

---

## 3. Lambda Times Out Before Textract Finishes

**Symptom:** Lambda logs show "Task timed out after 3 seconds" or whatever the default timeout is.

**Cause:** The default Lambda timeout is **3 seconds**. Textract takes 10–30 seconds for a 1–3 page PDF, and the polling loop needs time to check repeatedly.

**Fix:** Set the Lambda timeout to at least **3 minutes**:
1. Lambda Console → Configuration → General configuration → Edit
2. Set Timeout to **3 min 0 sec**
3. Save

For documents with 5+ pages, consider increasing to 5 minutes.

---

## 4. Lambda Can Call Textract But Can't Save Results

**Symptom:** CloudWatch logs show "Textract job succeeded" but then an `AccessDenied` error on `PutObject`. No JSON files appear in S3.

**Cause:** The Lambda's IAM role has `AmazonTextractFullAccess` but is **missing S3 write permissions**. Many tutorials only mention Textract permissions.

**Fix:** Attach `AmazonS3FullAccess` (or a scoped policy) to the Lambda's execution role:
1. Go to IAM → Roles → find your Lambda's role
2. Attach policies → search `AmazonS3FullAccess` → attach

See [`iam-policies/required-policies.md`](iam-policies/required-policies.md) for the full list.

---

## 5. "Textract and S3 Must Be in the Same Region"

**Symptom:** Textract returns `InvalidS3ObjectException` even though the PDF exists.

**Cause:** Your S3 bucket is in one region (e.g., `us-east-2`) but the Lambda/Textract is running in a different region (e.g., `us-east-1`). Textract can only access S3 objects in the same region.

**Fix:** Ensure **all** services are in the same region:
- S3 bucket
- Lambda function
- Textract (uses the Lambda's region automatically)

Check your S3 bucket region: S3 Console → bucket → Properties → AWS Region.

---

## 6. No CloudWatch Logs Appearing

**Symptom:** Lambda seems to run (S3 event fires) but there are no log entries in CloudWatch.

**Cause:** The Lambda's IAM role is missing `AWSLambdaBasicExecutionRole`, which grants permission to write logs.

**Fix:** Attach the `AWSLambdaBasicExecutionRole` managed policy to the role. If you created the Lambda through the console and let it create a role automatically, this is usually attached by default.

---

## 7. "Function code combined with layers exceeds the maximum"

**Symptom:** Error when deploying Lambda code.

**Cause:** This pipeline uses only `boto3` and standard library modules, which are included in the Lambda runtime. You should NOT need to upload any packages or layers.

**Fix:** Make sure you're pasting only `lambda_function.py` and not trying to upload a ZIP with extra dependencies. Everything this code needs is already available in the Python 3.12 Lambda runtime.

---

## 8. S3 Trigger Not Firing At All

**Symptom:** You upload a PDF to `incoming/` but Lambda never executes.

**Possible causes:**
1. **Trigger not configured:** Check Lambda → Triggers section. You should see an S3 trigger listed.
2. **Wrong prefix/suffix:** The filters are case-sensitive. `incoming/` ≠ `Incoming/`. PDF files must end in `.pdf` (lowercase) to match a `.pdf` suffix filter.
3. **Resource-based policy missing:** Lambda needs a resource policy allowing S3 to invoke it. This is created automatically when you add the trigger through the console, but may be missing if you configured it via CLI.

**How to debug:** Check CloudWatch Logs for the Lambda. If there are no log entries at all, the trigger isn't firing. If there are entries but with errors, the trigger works but the code is failing.

---

## Quick Diagnostic Checklist

If something isn't working, check these in order:

| # | Check | How |
|---|-------|-----|
| 1 | Is the S3 trigger configured? | Lambda Console → Triggers |
| 2 | Does the trigger have correct prefix/suffix? | Click on the S3 trigger to see filters |
| 3 | Is the Lambda timeout ≥ 3 minutes? | Lambda → Configuration → General |
| 4 | Does the role have all 3 policies? | IAM → Roles → your role → Permissions |
| 5 | Are all services in the same region? | Check S3 bucket region vs Lambda region |
| 6 | Are there CloudWatch logs? | Lambda → Monitor → View CloudWatch Logs |
| 7 | Does the filename have special characters? | Check if `urllib.parse.unquote_plus` is in the code |

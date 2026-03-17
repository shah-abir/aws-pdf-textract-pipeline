"""
AWS PDF Textract Pipeline — Lambda Function

Serverless pipeline that automatically extracts structured data from PDFs
using Amazon Textract. Triggered by S3 uploads, produces both raw Textract
output and a normalized JSON with key-value pairs, tables, and text lines.

Architecture: S3 (PDF upload) → Lambda (this function) → Textract (OCR) → S3 (JSON output)
"""

import json
import time
import re
import urllib.parse
import boto3
import os

textract = boto3.client('textract')
s3 = boto3.client('s3')

OUTPUT_BUCKET = os.environ['OUTPUT_BUCKET']
RAW_OUTPUT_PREFIX = os.environ.get('RAW_OUTPUT_PREFIX', 'textract-raw/')
NORMALIZED_PREFIX = os.environ.get('NORMALIZED_PREFIX', 'normalized/')


# =============================================================================
# SECTION 1: TEXTRACT PROCESSING
#
# Starts an async Textract job and polls until the document is fully analyzed.
# Async mode is required for multi-page PDFs. For 1-3 page documents, Textract
# typically completes in 10-30 seconds.
# =============================================================================

def run_textract(bucket, key):
    """Start an async Textract AnalyzeDocument job and poll until complete.

    Uses FORMS and TABLES feature types to extract:
    - Key-value pairs (form fields like 'Name: John Doe')
    - Tables (rows and columns)
    - Plain text (all lines and words)

    Returns:
        tuple: (job_id, blocks) where blocks is the full list of Textract blocks
    """
    response = textract.start_document_analysis(
        DocumentLocation={'S3Object': {'Bucket': bucket, 'Name': key}},
        FeatureTypes=['FORMS', 'TABLES']
    )

    job_id = response['JobId']
    print(f"Textract job started: {job_id}")

    while True:
        result = textract.get_document_analysis(JobId=job_id)
        status = result['JobStatus']

        if status == 'SUCCEEDED':
            print("Textract job succeeded")
            break
        elif status == 'FAILED':
            raise Exception(f"Textract failed: {result.get('StatusMessage')}")

        print(f"Status: {status}, waiting 5s...")
        time.sleep(5)

    blocks = result['Blocks']
    next_token = result.get('NextToken')
    while next_token:
        result = textract.get_document_analysis(JobId=job_id, NextToken=next_token)
        blocks.extend(result['Blocks'])
        next_token = result.get('NextToken')

    return job_id, blocks


# =============================================================================
# SECTION 2: TEXTRACT BLOCK PARSING
#
# Textract returns "blocks" — each block represents a piece of the document
# (a page, a line of text, a word, a form field, a table, a cell, etc.).
# Blocks reference each other by ID through "Relationships".
#
# These functions walk the block tree to extract human-readable data.
# =============================================================================

def build_block_index(blocks):
    """Create a lookup dictionary so any block can be found by its ID in O(1)."""
    return {b['Id']: b for b in blocks}


def get_text_from_children(block, block_index):
    """Extract concatenated text from a block's CHILD word blocks."""
    text = ''
    for rel in block.get('Relationships', []):
        if rel['Type'] == 'CHILD':
            for child_id in rel['Ids']:
                child = block_index.get(child_id, {})
                if child.get('BlockType') == 'WORD':
                    text += child.get('Text', '') + ' '
    return text.strip()


def extract_key_value_pairs(blocks, block_index):
    """Extract all form-style key-value pairs detected by Textract.

    Textract represents form fields as KEY_VALUE_SET blocks. Each KEY block
    has CHILD relationships (the label words) and VALUE relationships
    (pointing to another block whose children are the value words).

    Example output: {"Invoice Number": "12345", "Date": "2026-01-15", ...}
    """
    pairs = {}
    for block in blocks:
        if block['BlockType'] != 'KEY_VALUE_SET':
            continue
        if 'KEY' not in block.get('EntityTypes', []):
            continue

        key_text = ''
        value_text = ''

        for rel in block.get('Relationships', []):
            if rel['Type'] == 'CHILD':
                for cid in rel['Ids']:
                    child = block_index.get(cid, {})
                    if child.get('BlockType') == 'WORD':
                        key_text += child.get('Text', '') + ' '

            if rel['Type'] == 'VALUE':
                for vid in rel['Ids']:
                    val_block = block_index.get(vid, {})
                    for vrel in val_block.get('Relationships', []):
                        if vrel['Type'] == 'CHILD':
                            for vcid in vrel['Ids']:
                                vc = block_index.get(vcid, {})
                                if vc.get('BlockType') == 'WORD':
                                    value_text += vc.get('Text', '') + ' '
                                elif vc.get('BlockType') == 'SELECTION_ELEMENT':
                                    value_text += '[' + vc.get('SelectionStatus', '') + '] '

        key_text = key_text.strip().rstrip(':')
        value_text = value_text.strip()

        if key_text:
            if key_text in pairs:
                pairs[key_text] = pairs[key_text] + ' | ' + value_text
            else:
                pairs[key_text] = value_text

    return pairs


def extract_lines(blocks):
    """Extract all text lines from the document, grouped by page number.

    Returns: {1: ["Line 1 text", "Line 2 text", ...], 2: [...], ...}
    """
    pages = {}
    for block in blocks:
        if block['BlockType'] == 'LINE':
            page = block.get('Page', 1)
            pages.setdefault(page, []).append(block['Text'])
    return pages


def extract_tables(blocks, block_index):
    """Extract all tables as structured data.

    Each table contains:
    - title: The table's title (if Textract detected one)
    - headers: Column headers (first row)
    - rows: List of row dictionaries mapping header → cell value

    Returns: List of table dictionaries
    """
    tables = []
    for block in blocks:
        if block['BlockType'] != 'TABLE':
            continue

        title = ''
        for rel in block.get('Relationships', []):
            if rel['Type'] == 'TABLE_TITLE':
                for tid in rel['Ids']:
                    tb = block_index.get(tid, {})
                    title = get_text_from_children(tb, block_index)

        cells = []
        for rel in block.get('Relationships', []):
            if rel['Type'] == 'CHILD':
                for cid in rel['Ids']:
                    cell = block_index.get(cid, {})
                    if cell.get('BlockType') in ('CELL', 'MERGED_CELL'):
                        cell_text = get_text_from_children(cell, block_index)
                        cells.append({
                            'row': cell.get('RowIndex', 0),
                            'col': cell.get('ColumnIndex', 0),
                            'text': cell_text
                        })

        if not cells:
            continue

        max_row = max(c['row'] for c in cells)
        max_col = max(c['col'] for c in cells)

        headers = []
        for c in range(1, max_col + 1):
            header = next((cell['text'] for cell in cells
                          if cell['row'] == 1 and cell['col'] == c), f'Column_{c}')
            headers.append(header)

        rows = []
        for r in range(2, max_row + 1):
            row_data = {}
            for c in range(1, max_col + 1):
                cell_text = next((cell['text'] for cell in cells
                                 if cell['row'] == r and cell['col'] == c), '')
                row_data[headers[c - 1]] = cell_text
            if any(v.strip() for v in row_data.values()):
                rows.append(row_data)

        tables.append({
            'title': title,
            'headers': headers,
            'rows': rows
        })

    return tables


# =============================================================================
# SECTION 3: NORMALIZATION
#
# Combines all extracted data into a single, clean JSON document.
# This is generic and works with any PDF — invoices, forms, reports, etc.
# =============================================================================

def normalize(blocks, source_key, job_id):
    """Convert raw Textract blocks into a clean, structured JSON document.

    Output structure:
    {
        "metadata": { source file, job ID, page count },
        "form_fields": { all key-value pairs },
        "tables": [ structured table data ],
        "text": { all text lines by page },
        "summary": { document stats }
    }
    """
    block_index = build_block_index(blocks)
    kv_pairs = extract_key_value_pairs(blocks, block_index)
    pages = extract_lines(blocks)
    tables = extract_tables(blocks, block_index)

    page_count = max(pages.keys()) if pages else 0

    lines_flat = []
    for page_num in sorted(pages.keys()):
        lines_flat.extend(pages[page_num])

    block_type_counts = {}
    for b in blocks:
        t = b['BlockType']
        block_type_counts[t] = block_type_counts.get(t, 0) + 1

    return {
        'metadata': {
            'source_file': source_key,
            'textract_job_id': job_id,
            'page_count': page_count,
            'total_blocks': len(blocks),
            'block_types': block_type_counts,
        },
        'form_fields': kv_pairs,
        'tables': tables,
        'text': {
            'by_page': {str(k): v for k, v in sorted(pages.items())},
            'full_text': lines_flat,
        },
        'summary': {
            'total_form_fields': len(kv_pairs),
            'total_tables': len(tables),
            'total_lines': len(lines_flat),
        }
    }


# =============================================================================
# SECTION 4: LAMBDA HANDLER (Entry Point)
#
# This is the function AWS invokes when a PDF is uploaded to S3.
# It orchestrates the full pipeline: Textract → Raw JSON → Normalized JSON.
# =============================================================================

def lambda_handler(event, context):
    """Main Lambda handler — triggered by S3 ObjectCreated events.

    Flow:
    1. Read the S3 event to get the uploaded PDF's bucket and key
    2. URL-decode the key (S3 events encode special characters)
    3. Run Textract to extract text, forms, and tables
    4. Save raw Textract output to S3
    5. Normalize the output into structured JSON
    6. Save normalized JSON to S3
    """
    record = event['Records'][0]
    bucket = record['s3']['bucket']['name']
    key = urllib.parse.unquote_plus(record['s3']['object']['key'])

    print(f"Processing: s3://{bucket}/{key}")

    # --- Step 1: Run Textract ---
    job_id, blocks = run_textract(bucket, key)

    # --- Step 2: Save raw Textract output ---
    raw_output = {
        'source_bucket': bucket,
        'source_key': key,
        'job_id': job_id,
        'num_blocks': len(blocks),
        'blocks': blocks
    }

    filename = key.split('/')[-1]
    json_filename = re.sub(r'\.pdf$', '.json', filename, flags=re.IGNORECASE)
    raw_key = f"{RAW_OUTPUT_PREFIX}{json_filename}"

    s3.put_object(
        Bucket=OUTPUT_BUCKET, Key=raw_key,
        Body=json.dumps(raw_output, indent=2),
        ContentType='application/json'
    )
    print(f"Saved raw Textract output → s3://{OUTPUT_BUCKET}/{raw_key}")

    # --- Step 3: Normalize and save structured JSON ---
    try:
        normalized = normalize(blocks, key, job_id)
        norm_key = f"{NORMALIZED_PREFIX}{json_filename}"

        s3.put_object(
            Bucket=OUTPUT_BUCKET, Key=norm_key,
            Body=json.dumps(normalized, indent=2),
            ContentType='application/json'
        )
        print(f"Saved normalized output → s3://{OUTPUT_BUCKET}/{norm_key}")

        print(f"Pages: {normalized['metadata']['page_count']} | "
              f"Form fields: {normalized['summary']['total_form_fields']} | "
              f"Tables: {normalized['summary']['total_tables']} | "
              f"Lines: {normalized['summary']['total_lines']}")

    except Exception as e:
        print(f"Normalization failed (raw output still saved): {e}")
        raise

    return {
        'statusCode': 200,
        'body': json.dumps({
            'message': 'Processing complete',
            'raw_output': raw_key,
            'normalized_output': norm_key
        })
    }

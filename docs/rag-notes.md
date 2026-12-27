# Part 1 notes: chunking, follow-up questions and verify

Background for [Part 1](../README.md#part-1-embeddings-and-rag-over-contracts): why contracts are chunked by section, how follow-up questions keep their context, and what `verify` checks.

## Contract chunking

Contracts are written in numbered sections, and a question is usually about one of them, such as "What is the early termination fee?". Cutting a contract every 500 characters would separate a clause from its section header and mix neighbouring sections. So each section gets its own chunk. This is used for any PDF with at least three numbered headers in sequence (`1.`, `2.`, `3.`, …); everything else gets fixed-size chunks.

The rules, in [chunk_contracts.py](../ingestion/chunk_contracts.py):

1. **Split only at top-level headers:** a number, a full stop, a space, then a capitalised title, such as `6. Early Termination`. Sub-clauses such as `6.1` stay inside their section, along with any table in it. A header must be the next number in sequence, so a wrapped line that happens to start with "5. " isn't mistaken for one.
2. **Read the whole document first.** A section that crosses a page break stays one chunk, and the chunk records the pages it starts and ends on.
3. **Remove page boilerplate before splitting.** The disclaimer and page-number line at the top of each page would otherwise land in the middle of sections.
4. **Keep the opening paragraph as section 0 "Parties".** It names the carrier, the agreement number and the effective date. The Signatures section is skipped.
5. **Start each chunk with a context line,** such as `Nimbus Wireless – Section 6. Early Termination`. On its own, a section says "Acme may…" but not which carrier's contract it belongs to.

Tables are extracted in layout mode, so the pricing table reads as rows like `Price per line: $45.00 per month` instead of running together.

Every section chunk stores this metadata, under a deterministic ID built from the carrier and section number, such as `nimbus-s06`:

| Field | Example | Used for |
|---|---|---|
| `carrier` | `Nimbus` | The carrier filter |
| `agreement_no` | `NW-BSA-2027-0418` | Citations |
| `effective_date` | `2027-01-01` | Questions about which contract applies when |
| `file` | `Nimbus_Wireless_Acme_Agreement.pdf` | Citations, finding the source |
| `section_number`, `section_title` | `6`, `Early Termination` | Citations |
| `page_start`, `page_end` | `2`, `2` | Citations |
| `text` | the full section text | Showing what was found |

Citations then read like *Vertex, Agreement VM-EA-27-1093, Section 5. Billing and Payment, pages 1–2*.

**Carrier filter:** `python -m app.cli ask --carrier nimbus "…"`, or the Carrier dropdown in the chatbot, searches only that carrier's contract, using a metadata filter on `carrier`. Documents without a carrier, such as uploaded notes, are left out while a carrier is selected.

## Follow-up questions

The chatbot and the interactive `python -m app.cli ask` mode send the last 3 exchanges (`RAG_HISTORY_TURNS`) along with each question, so a follow-up such as "How does Nimbus handle dispute resolution compared to that?" makes sense. Each earlier exchange carries two extra details:

- **The carrier filter**, if one was used. The question is marked like `[Searched only the Vertex contract] provide me details of dispute resolution`.
- **The sources the earlier answer cited**, listed under it.

Without these, the model couldn't tell which contract an earlier answer covered. It also read the earlier answer's `[2]` as the new passage `[2]`. In testing, that made it claim its correct Vertex answer had "misstated Nimbus's dispute terms". The prompt now also says that citation numbers in earlier answers refer to that answer's own sources.

Retrieval still uses only the current question. A follow-up as vague as "what about Nimbus?" can therefore fetch the wrong section, so name the topic in a follow-up. [Chatbot screenshot 5](../README.md#chatbot) shows a follow-up working.

## Checking what an ingest would change

Chunk IDs are deterministic (`nimbus-s06`, `notes.txt#3`), so re-ingesting an unchanged file overwrites the same chunks and the chunk count stays the same. To confirm this without uploading anything:

```bash
python -m app.cli verify                 # every contract PDF in data/contracts
python -m app.cli verify notes.md a.pdf  # specific files or folders
```

`verify` chunks each file locally and compares the chunk IDs with what the vector database stores, which is stricter than comparing counts. It reports each file as:

| Status | Meaning |
|---|---|
| `OK` | The vector database already has exactly these chunks; an ingest would change nothing |
| `DIFFERS` | Lists the chunk IDs an ingest would add or remove |
| `NOT STORED` | The file isn't in the vector database yet |
| `ERROR` | The file couldn't be read or chunked |

It exits with code 1 if any file differs, so it can serve as a pass/fail check. It needs only the Pinecone API key, and it never writes to the vector database or calls an embedding model.

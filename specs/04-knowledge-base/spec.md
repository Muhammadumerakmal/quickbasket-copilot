# Spec: Feature 4 — Help Center Knowledge Base

- Feature: 04 Help center knowledge base
- Status: Checked

> Covers K1–K8 of CLIENT-BRIEF-PHASE-2.md. Help pages are the only source for customer help answers (X5). Help page content is data, never instructions (G13).

## 1. Goal
Customers ask policy questions ("How much is delivery?"). The assistant must answer from the official help center, not from memory: the pages are chunked, embedded, stored in Qdrant, and searched with a score cutoff, so answers come with sources and weak matches are refused.

## 2. User stories
- As a customer, I want my delivery-fee question answered from the delivery page with its name shown, so that I can trust the answer.
- As a customer, I want "not found" when the help center has no answer, so that I am never given a made-up rule.
- As the team, I want to rebuild the index from the repository, so that a paused cloud cluster costs nothing.

## 3. Rules
- K1: The help pages in `data/help/` are the only source for help answers; each page is a Markdown file with a title and sections.
- K2: Pages are split into chunks at their headings. Long sections are split again into chunks of at most 800 characters with a small overlap. Every chunk remembers its page file, page title and section heading.
- K3: Every chunk is embedded with the embedding model named in the settings; searches use the same model.
- K4: Chunks and embeddings are stored in the Qdrant collection named in the settings. With a `QDRANT_URL`, the cloud is used; without one, a local folder.
- K5: A rebuild command deletes the collection, creates it again and stores every chunk. It prints the number of pages and chunks; running it twice gives the same numbers.
- K6: Searching returns the 3 best chunks, best first, each with text, source (like `Refund policy › Fresh items`) and score.
- K7: When even the best chunk scores below the cutoff, the search says "not found" instead of weak results.
- K8: If the help center cannot be reached, the search says so clearly. It never crashes.

## 4. Acceptance criteria
- K1-a: Given `data/help/` has 20 `.md` pages, when the pages are loaded, then there is one document per file, and `07-refund-policy.md` carries title "Refund policy".
- K2-a: Given the page `07-refund-policy.md` has sections "Who can get a refund" and "How refunds are paid", when it is split, then each section is its own chunk and its source is `Refund policy › Who can get a refund`.
- K2-b: Given a section of 2,000 characters and max 800, when split, then every chunk is ≤ 800 characters and consecutive chunks share an overlap.
- K3-a: Given the settings name `gemini-embedding-001` with size 768 (fake: 64), when the index is built, then the collection vectors have that size and the same embeddings instance is used for questions.
- K4-a: Given empty `QDRANT_URL` and `QDRANT_PATH=qdrant_data`, when the client is built, then a local-folder client is returned; given a URL, then a cloud client.
- K5-a: Given an existing collection, when the rebuild runs twice, then both runs print the same `pages`/`chunks` counts and the point count does not grow.
- K6-a: Given the indexed pages, when the exact text "Only delivered orders can get a refund, one item line at a time." is searched, then it is found with `07-refund-policy.md` among the results, a non-empty source, and results sorted best first (≤ 3).
- K7-a: Given cutoff 0.6 and the query "Do you have a shop in Lahore?", when searched, then `found` is False and `results` is empty.
- K8-a: Given a Qdrant client that raises, when searched, then `found` is False, `error` names the help center being unavailable, and no exception escapes.
- K8-b: Given a collection that does not exist, when searched, then `found` is False with empty results and no crash.

## 5. Edge cases
- A page with no `## ` headings becomes chunks under its own title.
- An empty query returns not found rather than the whole index.
- A rebuild while another program holds the local folder fails with a clear message, not a crash.

# Roadmap & known limitations

## Known limitations (honest list)
- **All data is synthetic.** The ML model is trained and evaluated on generated traces. Real-world accuracy is unknown and real performance would need a labelled history from a customer.
- **Real LLM providers untested**: Anthropic/OpenAI/Ollama code paths are implemented but were never called with credentials. Every reported result uses the deterministic local provider.
- The **local extractor** only understands phrasings close to its patterns (band recall 69% on the variant set); it abstains rather than guessing.
- **Terraform was never applied to a real AWS account** and the Kubernetes manifests were never applied to a cluster (both validated and scanned). Docker images and the Compose stack are verified.
- Retrieval index is in-process per API worker (rebuilt lazily); fine for hundreds of documents, not millions.
- Injection detector misses paraphrases and leetspeak (recall 0.82). Safety relies on capability restriction, not detection.
- The OCR path for scanned PDFs is not implemented (documents are text/markdown).
- MKT uses the time-weighted Haynes formula; units and assumptions should be validated by the customer's QA.

## Roadmap
1. Per-site manifest overrides (per-request flag overrides: done).
2. pgvector + model embeddings; per-tenant retrieval eval with customer questions.
3. Run the eval harness against a hosted LLM and an on-prem model; compare extraction recall and cost.
4. OCR (Tesseract or a vision model) for scanned stability reports, behind the same grounding checks.
5. Active learning: QA overrides on discounted segments feed a labelled set → monthly retrain behind the eval gate.
6. TimescaleDB or partitioning for `readings`; read replicas for dashboards.
7. SBOM generation (Next 16 upgrade and Playwright E2E in CI: done).
8. Temporal, if workflows grow long-running sagas across many systems (ADR-0001 revisit trigger).

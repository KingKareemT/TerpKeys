# Local AI feasibility decision

Status: evaluated experimentally; excluded from operational application.

Local Ollama inference with Qwen2.5 and Qwen3.5 models was technically feasible using existing resources at $0 additional cost. Two controlled five-scenario interpretation batches each achieved only one fully passing response. Errors included pricing misclassification, omitted uncertainty labels, and invented fees. The second batch produced invented monetary amounts in three responses. The small manually assessed evaluation does not establish general model reliability.

The application therefore uses deterministic Python for financial assessment, recommendation ranking, and explanations. AI does not collect, approve, maintain, or interpret operational housing records. Experimental scripts, model weights, and raw results are excluded from this curated version and are unnecessary to run or test it. Future integration would require independent accuracy validation and explicit scope approval.

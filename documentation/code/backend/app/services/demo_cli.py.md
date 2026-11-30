# `backend/app/services/demo_cli.py`

## Purpose
Minimal Python CLI demo (`python -m app.services.demo_cli`) supporting `--mode integrated` (default, running `IntegratedAnalysisEngine`) and `--mode baseline` (running `VerticalSliceService`). Remains offline retrieval-only unless both `--allow-external-llm` and `ALLOW_EXTERNAL_LLM=true` are set.

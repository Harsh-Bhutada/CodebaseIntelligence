# `frontend/src/features/repositories/JobProgressBanner.tsx`

## Purpose
Displays live `JobStatusDTO` progress (`kind`, `status`, `stage`, progress bar percentage, and error details) with an explicit `Resume status check` button when polling pauses due to transient errors or poll bounds. Preserves `delete` completion visibility even when `job.repo_id` becomes `null`.

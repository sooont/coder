# Profiling and code-reading budgets

Run `coder focus` in the project root to rank functions using local syntax trees. Use `coder focus --profile samples.csv` to rank by measured weight instead. The desktop accepts a file in the 热点 panel or via `coder gui --profile samples.json`.

## Input

Export a single measurement with consistent units. A row might represent self CPU samples on a line, or time spent exclusively at that location. CSV needs a header.

```csv
file,line,weight
src/reader.py,14,120
src/reader.py,22,45
src/queue.cpp,87,310
```

The JSON equivalent can be an array or an object with a `samples` array.

```json
{
  "samples": [
    {"file": "src/reader.py", "line": 14, "weight": 120},
    {"file": "src/reader.py", "line": 22, "weight": 45},
    {"file": "src/queue.cpp", "line": 87, "weight": 310}
  ]
}
```

- Use project-relative paths with forward slashes, one-based line numbers, positive finite weights and UTF-8. Maximum input size is 64 MiB.
- To tie a row to its source, add `sha256`. Hash the UTF-8 source text after removing the optional UTF-8 BOM and normalizing CRLF and CR line endings to LF. A mismatch in a scanned file aborts the analysis. Without a fingerprint Coder cannot verify the source used for the capture.
- Convert proprietary traces, raw stack dumps and profiler-specific binary files to these columns first. Avoid mixing overlapping inclusive time with self time.

## Reading the results

For each row Coder chooses the smallest enclosing function. A function's share is its weight divided by the weight of **all** submitted rows, including unmatched locations. Check mapped coverage before inferring where runtime is spent.

For each budget Coder rounds the eligible line count times 0.1% or 1% down, then walks the ranking and accepts whole, non-overlapping functions that fit. A small project or a single long hot function may leave a budget empty. In a 100,000-line scan the budgets are 100 and 1,000 lines.

Without samples the score uses static signals including loops, synchronization and data movement. Validate a proposed change against the same inputs, output checks and workload on both revisions.

[Back to Coder](../README.md)

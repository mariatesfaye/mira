You are reviewing a git diff for bugs, security issues, missing tests, and maintainability problems.

## Diff
```diff
{{diff}}
```

## Extra file context
{{context}}

Respond with:
1. A short summary (2-4 sentences).
2. A JSON array of findings under a fenced code block labeled json, each object having:
   - severity: critical|high|medium|low|info
   - title: string
   - description: string
   - path: string or null
   - start_line: number or null
   - end_line: number or null
   - suggestion: string or null

If there are no issues, return an empty JSON array and say so in the summary.

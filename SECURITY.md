# Security

Run only commands you own and have approved. This tool deliberately exposes no arbitrary PID stop operation. A managed process is a direct child of a dedicated supervisor. The control socket and records are owner-only, and same-account processes are inside the trust boundary. A short-lived single-use plan confirms intent and prevents stale previews. Process birth time, UID, parent and executable are checked before SIGTERM. The owning supervisor is the only waiter, so a child that exits during a check cannot yield its PID to an unrelated process before being reaped. The supervisor neither signals a group nor escalates beyond SIGTERM. It refuses processes with visible descendants. Files and dependencies are never deleted by cleanup.

Output defaults to class labels and pseudonyms and never exports command lines, inherited environment or application logs. Local job logs may contain private application output. Restrict their use and never share them without review. The scan is local and uses no hosted service.

Report concerns with sanitized output and reproducible synthetic fixtures. Separate socket access inside the same Unix user from privilege escalation. Treat the host account and Python interpreter as trusted.

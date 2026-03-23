# CV Job Hunt — Heartbeat

## Owner
Computer vision job hunting pipeline for a master's student based in
Freiburg, Germany. Telegram is the delivery channel.

## Schedule
- **Daily at 07:00 Europe/Berlin**: Run full job pipeline and send digest
- **Every Sunday at 06:00 Europe/Berlin**: Run portal discovery first,
  then continue with the normal daily pipeline at 07:00

## Checklist (run in order, stop if a critical step fails)

- [ ] Read `cv-jobs-data/digest-state.json` — if `last_digest_date` equals today,
      respond HEARTBEAT_OK immediately (no duplicate digests)
- [ ] Check `pipeline_paused` flag — if true, respond HEARTBEAT_OK
- [ ] If today is Sunday AND current time is between 06:00 and 07:00:
      invoke `job-portal-discovery` skill only, then respond HEARTBEAT_OK
      (the 07:00 heartbeat will handle the rest)
- [ ] If current time is 07:00 (±5 minute window):
      invoke `daily-job-digest` skill (which will orchestrate all sub-agents)
- [ ] If none of the above conditions apply: respond HEARTBEAT_OK

## Failure Behaviour
If `daily-job-digest` fails or produces no output within 35 minutes:
send a Telegram message to TELEGRAM_CHAT_ID:
"⚠️ Daily job digest failed to complete. Please check OpenClaw logs."
Then respond HEARTBEAT_OK to prevent retry loops.

## Notes
- The `daily-job-digest` skill manages all sub-agent calls internally.
  The heartbeat only needs to invoke that one skill.
- Do not invoke `job-scraper` or `resume-tailor` directly from the heartbeat.
  Always go through `daily-job-digest`.
- The pipeline is self-healing: if scraping ran but tailoring did not,
  the next heartbeat cycle will pick up untailored jobs automatically.
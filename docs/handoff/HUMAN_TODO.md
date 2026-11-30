# Things only Krishay can do

Claude Code: add items here instead of stopping. Never ask for secrets in chat or commit them.
Krishay: tick items as you finish them and tell Claude Code in your next prompt.

## Before or during the build (nothing here blocks Claude Code; it uses dev auth and synthetic data)
- [ ] **Create a Supabase project** (free plan) and switch on email sign-in. Make sure it uses the new
      asymmetric **JWT signing keys**. Put these in your local `.env` (never in Git):
      `AUTH_MODE=jwks`, `AUTH_JWKS_URL=https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`,
      `AUTH_ISSUER=https://<project-ref>.supabase.co/auth/v1`, `AUTH_AUDIENCE=authenticated`.
      Share the project URL and anon key with your partner for the mobile app.
- [ ] **Get one real statement CSV** from your own bank, **redact it** (replace names, account
      numbers, UPI ids, reference numbers; keep the exact column headers, date format and layout),
      and give it to Claude Code to verify the `generic_indian_bank_v1` profile. Never commit the
      unredacted file.
- [ ] Protect `main` on GitHub: Settings > Branches > add rule for `main`: require a pull request and
      require status checks "API checks / test" and "Secret scanning" to pass.
- [ ] Make sure the GitHub CLI is installed and logged in (`gh auth status`) so Claude Code can open
      and merge PRs.

## After the build
- [ ] Read the learning notes in `docs/learning/` and the PRs; ask about anything unclear.
- [ ] Choose hosting for the beta so the iPhones can reach the API (it needs HTTPS). Candidates:
      Supabase Postgres for the database plus a small container host for the API and worker.
      Compare current free tiers before deciding.
- [ ] Run `scripts/dev.py demo` yourself on a clean database.
- [ ] Review `docs/handoff/PROGRESS.md` for open blockers, then tag `v0.1-private-beta`.

## Added by Claude Code
(Claude Code appends new items here with the date and the reason.)
- [x] 2026-11-30: **Review, then tag `v0.1-private-beta`** (tagged by Krishay on 2026-11-30) (Claude Code does not create tags).
      Before tagging: (1) read `docs/release-notes-v0.1.md` and `docs/runbook.md`; (2) on your laptop
      run `scripts\dev.py check` and `scripts\dev.py demo` (expect 10 PASS and 38/38);
      (3) protect `main` (item above) if not done. Then:
      `git switch main; git pull; git tag -a v0.1-private-beta -m "v0.1 private beta"; git push origin v0.1-private-beta`.
      Still open after the tag (not blockers for a private beta): Supabase project, hosting, a
      redacted real statement for the generic profile and a second bank format.
- [ ] 2026-11-30: **Second bank format (M12) is blocked** until you send one redacted real CSV
      (first item in "Before or during the build"). Tip: HDFC's "Delimited" and Kotak's yearly CSV
      are the most likely to work (see `docs/provider-matrix.md`). Use `POST /api/v1/imports/detect`
      first: it shows which columns match.
- [ ] 2026-11-30: **Fill the gaps in `docs/provider-matrix.md`** if you use SBI, PhonePe or BHIM:
      their official pages could not be read from the cloud. Check in the app or website which
      download formats you see and tell Claude Code (no screenshots with account details).
- [ ] 2026-11-30: You now have a personal cloud environment **"finance-ai"** that allows only the
      official bank/app/RBI help sites (for the provider research). Use it for this project's cloud
      sessions; your Default environment is unchanged.
- [ ] 2026-11-30: **When you host the API behind a proxy** (most hosts have one), set
      `TRUST_PROXY_HEADERS=true` there, and only there. Without it every user shares the proxy's
      address for the "before sign-in" limit. Never turn it on without a proxy: then the header can
      be faked.
- [ ] 2026-11-30: **Keep `backups/` on an encrypted disk** (BitLocker on Windows). The dump files
      are a full, unencrypted copy of the database. See `docs/threat-model.md`, accepted risks.
- [ ] 2026-11-29: **Send one redacted real bank statement CSV** (see "Before or during the build"
      above). Until then the `generic_indian_bank_v1` profile is labelled "not yet verified", and a
      second bank format (M12) stays blocked.
- [x] 2026-11-29: **Merge the M5-M8 work into `main`.** Done: M5-M9 merged in PR #8.
- [ ] 2026-11-29: **Create the Supabase project** (first item above) when you want real sign-in;
      until then use `scripts/dev.py token <email>` (development only).

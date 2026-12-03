# UI spec — match design/mockups exactly

The approved screens are in `design/mockups/*.dc.html`. They use a small templating runtime (`<x-dc>`,
`{{ holes }}`, `<sc-if>`, `<sc-for>`, and a `class Component extends DCLogic` script). Treat them as the
visual and content reference: port each to a React + TypeScript page with the same layout, copy,
colors, spacing and interactions. Replace sample data with live data from the backend.

## Design tokens
| Token | Value | Use |
|---|---|---|
| navy | #1B2A5C | header, primary buttons, AI bubbles |
| navy-2 | #2B3D78 | phone screen panels |
| saffron | #F2A25C | active nav underline, accents on navy |
| saffron-ink | #B35A12 / #9A4A0E | saffron text on white, Approval mode |
| maroon | #8C2232 | Copilot mode, needs-you states |
| green | #1E7A47 | Auto mode, success, Approve |
| red | #C23A3A / #B3261E | End call, failed checks |
| ink | #1C2030 | body text |
| muted | #545B6E | secondary text (passes 4.5:1 on white) |
| line | #DDE1EA | card borders |
| bg | #F5F6FA | page background |
| tints | #EEF1F8 navy · #FCEFE4 saffron · #F8E9EC maroon · #E6F4EC green · #F0F1F4 grey | chips, customer bubbles |
| fonts | Inter (body), Space Grotesk 600/700 (headings, big numbers) | Google Fonts |
| radius | cards 12–16px, buttons 10px, chips 999px | |
| touch | buttons ≥ 44px tall | |

Header (all console pages): navy bar, "Saathi" + "NutriPunch support", nav: Live calls · Copilot · Dashboard · Insights · Settings · SOPs · Test Call Lab (active item has a 2px saffron underline). Layouts are fluid; three-column pages wrap to one column on phones.

## Screens
1. **Customer.dc.html — customer call page (390×844 phone).** Brand header + timer, mic orb with level bars, "Saathi is listening · <language>", live captions (You / Saathi), follow-up message card, recording notice, buttons "Talk to a person" and "End call". Real version: mic capture + playback + live captions from the backend.
2. **Main.dc.html — Live call console (Autopilot + approval).** Left: live calls list (name, time, language, reason, mode chip) + today mini-stats. Centre: caller header (masked phone, OTP status), language/mode/noise chips, Memory strip, transcript bubbles (customer grey left with English translation; Saathi navy right with latency and "interrupted" tag), tool-call chips (policy ID, mode). Right: approval card (from/to, order status, checks, Approve/Reject → "Approved", AI resumes), Customer card (mood, dispute risk, LTV, subscriptions), Supervisor controls (Listen, Whisper, Take over → Copilot) + whisper input.
3. **Copilot.dc.html — Copilot + hand-back.** Maroon banner "You are leading this call…"; transcript as two columns (what was said | English); tool chips (skip done + ₹ saved, OTP passed, refund → Copilot). Right: Summary, Suggested reply (with policy), Prepared action (Approve refund), then "Hand back to Saathi" → green banner and Saathi's closing turn in Tamil-English.
4. **Settings.dc.html — Your apps, your rules.** 1) Connected apps grid (6 connectors + "Add custom connector"). 2) "What Saathi may do": one row per action with a 4-way segmented control Auto/Approval/Copilot/Off (colors green/saffron/maroon/grey) + legend. 3) Safety limits: refund auto limit, OTP-required list, handoff triggers. Buttons: "Test changes first" (→ Test Call Lab), "Publish changes".
5. **Dashboard.dc.html.** Headline sentence + 6 tiles; panels "Why customers called" (bars), "Languages spoken" (stacked bar + legend), "Retention" (requests, saved, cancelled, top reason); "Recent calls" table.
6. **Insights.dc.html — Insights agent (in the Gemini Enterprise app).** Manager question bubble; answer card with a bolded first sentence, bullets, source chips (BigQuery call log, Drive SOP); "Draft an SOP for this" → draft SOP card (steps, "Draft · not live", "Test it in Test Call Lab"). Ask box at the bottom. In the real build this conversation happens inside the Gemini Enterprise app; this page mirrors it for the console.
7. **TestLab.dc.html — Test Call Lab.** Header with pass summary; persona list (click to select, Pass/Fail); scorecard of checks (✓ green / ! red with note); "Listen to the call", "Open settings".
8. **SOPs.dc.html — Train Saathi (SOPs page).** Tabs SOPs / Policies / Glossary. Left: SOP list grouped by area (Orders, Subscriptions, Returns and refunds, Sales) with Live/Draft badges and "+ New SOP". Right: editor with When to use, numbered Steps (+ Add step), Allowed tools (selected chips navy), Hand to a person when, Policies cited, note "Drafted by the Insights agent from N calls", buttons Test in Test Call Lab → result banner → Publish (enabled only after a pass) → badge turns Live, hint "Saathi uses this from the next call".
   **Add (not in the mockup): Train Saathi chat panel** on the right of the editor (stacks below on narrow screens): text input + mic button; SOP Manager replies show a clarifying question, or a diff card "Live v3 → Draft v4" (added steps green #E6F4EC, removed steps struck through on #FBEDEC), inline test results (pass/fail per persona), buttons Run tests · Publish · Undo last change; a Version history list (version, who, when, request text).
9. **EnterpriseChat.dc.html — Saathi Insights inside the Gemini Enterprise app (illustration only).** Shows how the registered agent appears in the real app (sidebar Agents › Saathi Insights; Q&A with numbered sources; "Draft an SOP for this" → draft text + "Saved as a draft in Saathi → SOPs"). Do NOT build this page in the console; the real thing is the Gemini Enterprise app. Use it to design the agent's replies.

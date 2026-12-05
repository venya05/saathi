# Demo script (video ≤ 2 minutes)

| Time | Segment | What must be on screen |
|---|---|---|
| 0:00–0:08 | Hook | Robotic "Press 1…" menu cut off by Saathi: "Haan ji, boliye." Latency badge visible. |
| 0:08–0:43 | Call 1, Hinglish, traffic noise | Interruption, policy ID, OTP, address changed (Auto), follow-up message |
| 0:43–1:18 | Call 2, Tamil-English | Retention skip, one upsell, OTP, Copilot, hand-back |
| 1:18–1:35 | Train Saathi | Agent says a new rule in Hinglish → diff → tests pass → Publish |
| 1:35–2:00 | Proof | Settings (modes), dashboard, Insights agent in the Gemini Enterprise app drafting an SOP |

## Call 1 — Ramesh Kumar (+91 98XXX XX210), Hinglish, traffic noise
1. Saathi opens with the consent line. Ramesh: "Mera order kab aayega?" Saathi knows him by phone number and reads order #4417 status.
2. Ramesh interrupts mid-answer: "Wait, address change karna hai, Indiranagar shift ho gaya." Saathi stops at once.
3. Saathi checks POL-SHIP-03 (allowed before packing), sends OTP; Ramesh reads the code (pauses between digits are fine: Saathi waits ~1.5 s while a code is pending). She reads back pincode 560038.
4. `update_address` is in **Auto** mode (Settings): the address changes at once; Saathi confirms and sends the follow-up message.

## Call 2 — Priya Iyer (+91 94XXX XX031), Tamil-English
1. "Subscription cancel pannunga, too much stock irukku." Saathi loads the brand's **subscriptions SOP** (`get_sop`, live v2) and follows it: asks the reason → too much product.
2. The SOP says: too much product → offer to skip next month or pause 1–3 months. Saathi offers a skip; she takes 2 months; `skip_subscription` (Auto). ₹1,798 saved.
   (The cancel flow follows the brand's SOP, not code. If she still wants to cancel, Saathi calls `cancel_subscription` and **Settings** decide what happens: it's in **Copilot** mode, so a teammate gets the call with the cancellation prepared. Code only enforces a safety cap of 3 retention offers and never refuses a cancellation she insists on. Change the SOP in Train Saathi and the behaviour changes on the next call. A "pause for 1–3 months" request is `pause_subscription`, Auto.)
3. One upsell (she's happy): add the new mango flavour to the next box; `add_to_next_box`.
4. "Last box damaged-aa vandhuchu, ₹4,000 refund venum." OTP verified. Refund > ₹1,500 + damaged item → Copilot.
5. Agent sees English summary, suggested reply, prepared refund; approves; taps Hand back.
6. Saathi confirms in Tamil-English, sends the follow-up message, closes the ticket.

## Train Saathi (SOP Manager)
1. On the SOPs page, the agent says into the mic: "Jab customer bole parcel damaged hai aur amount ₹500 se kam hai, photo mat maango, seedha replacement bhej do."
2. SOP Manager: "This changes 'Damaged item, partial refund'. Replacement is in Approval mode in Settings; keep approval?" → agent: "Haan, approval rehne do."
3. Diff card Live v1 → Draft v2; tests run on the draft; 6/6 pass.
4. Agent: "Publish." → Live v2, used from the next call.

## Checklist
- [ ] Hook · interruption · Hinglish + Tamil-English with real background noise
- [ ] Policy ID on screen · real data change (address, skip, add-on, refund)
- [ ] OTP before address change + refund · Copilot · hand-back
- [ ] Approval: no longer in Calls 1–2 (address change is Auto). Show it in Settings (refund above ₹1,500, replacement) and in Train Saathi ("keep approval?")
- [ ] Latency on screen · dashboard (AI resolution %, revenue saved, cost/call)
- [ ] Memory Bank recall shown · Agent Identity/Gateway (or audit log) shown
- [ ] Insights agent answering in the Gemini Enterprise app
- [ ] SOP Manager: spoken rule → diff → tests on draft → publish
- [ ] Under 2 minutes; LinkedIn post with #BuildwithGemini tagging Google Cloud, YourStory, Hack2skill

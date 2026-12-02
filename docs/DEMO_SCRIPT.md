# Demo script (video ≤ 2 minutes)

| Time | Segment | What must be on screen |
|---|---|---|
| 0:00–0:10 | Hook | Robotic "Press 1…" menu cut off by Saathi: "Haan ji, boliye." Latency badge visible. |
| 0:10–0:50 | Call 1, Hinglish, traffic noise | Interruption, policy ID, approval tap, follow-up message |
| 0:50–1:30 | Call 2, Tamil-English | Retention skip, one upsell, OTP, Copilot, hand-back |
| 1:30–2:00 | Proof | Settings (modes), dashboard, Insights agent in the Gemini Enterprise app drafting an SOP |

## Call 1 — Ramesh Kumar (+91 98XXX XX210), Hinglish, traffic noise
1. Saathi opens with the consent line. Ramesh: "Mera order kab aayega?" Saathi knows him by phone number and reads order #4417 status.
2. Ramesh interrupts mid-answer: "Wait, address change karna hai, Indiranagar shift ho gaya." Saathi stops at once.
3. Saathi checks POL-SHIP-03 (allowed before packing), sends OTP, confirms pincode 560038. `update_address` is in Approval mode → appears in the console queue.
4. Supervisor taps Approve; Saathi confirms and sends the follow-up message.

## Call 2 — Priya Iyer (+91 94XXX XX031), Tamil-English
1. "Subscription cancel pannunga, too much stock irukku." Reason = too much product.
2. One offer: skip 2 months. She accepts; `skip_subscription` (Auto). ₹1,798 saved.
3. One upsell (she's happy): add the new mango flavour to the next box; `add_to_next_box`.
4. "Last box damaged-aa vandhuchu, ₹4,000 refund venum." OTP verified. Refund > ₹1,500 + damaged item → Copilot.
5. Agent sees English summary, suggested reply, prepared refund; approves; taps Hand back.
6. Saathi confirms in Tamil-English, sends the follow-up message, closes the ticket.

## Checklist
- [ ] Hook · interruption · Hinglish + Tamil-English with real background noise
- [ ] Policy ID on screen · real data change (address, skip, add-on, refund)
- [ ] OTP before refund · approval · Copilot · hand-back
- [ ] Latency on screen · dashboard (AI resolution %, revenue saved, cost/call)
- [ ] Memory Bank recall shown · Agent Identity/Gateway (or audit log) shown
- [ ] Insights agent answering in the Gemini Enterprise app
- [ ] Under 2 minutes; LinkedIn post with #BuildwithGemini tagging Google Cloud, YourStory, Hack2skill

/* Plain-English visual flow definitions + interactive scenario walkthrough paths.
 * Zero code jargon: every box explains what happens in simple terms anyone can follow. */
window.HOW_IT_WORKS = {
  diagrams: [
    {
      id: "big_picture",
      tab: "1. Big Picture (Easy to Follow)",
      width: 2480,
      height: 1520,
      bands: [
        { y: 20, h: 170, label: "START · TWO WAYS A QUESTION ENTERS", tone: "input" },
        { y: 206, h: 314, label: "STEPS 1 & 2 · GATHER PAST DATA & READ WRITTEN RULES", tone: "ai" },
        { y: 536, h: 316, label: "STEPS 3 & 4 · CALCULATE NUMBERS & INSPECT AD IMAGES / VIDEOS", tone: "code" },
        { y: 890, h: 360, label: "STEPS 5 & 6 · DRAFT SAFE BUDGET, AI REVIEW & MISTAKE CATCHER", tone: "ai" },
        { y: 1270, h: 226, label: "STEP 7 · INDEPENDENT CHECK, OUTPUTS & SAFE PACKAGING", tone: "data" }
      ],
      nodes: [
        // Band 1: Entry
        { id: "in_batch", x: 240, y: 110, w: 230, h: 58, kind: "input", badge: "MODE A", title: "500 Client Questions", sub: "Batch run (e.g. 'Split $500')" },
        { id: "in_chat", x: 760, y: 110, w: 230, h: 58, kind: "input", badge: "MODE B", title: "Live Chat Desk ('Ask')", sub: "e.g. 'Try $40 instead'" },
        { id: "in_router", x: 1130, y: 110, w: 224, h: 58, kind: "code", badge: "CODE", title: "Understand Chat Question", sub: "Match brand, city, or clarify" },
        { id: "out_clarify", x: 1500, y: 110, w: 224, h: 58, kind: "input", badge: "CHAT", title: "Ask User or List History", sub: "If ambiguous -> offer choices" },
        { id: "data_files", x: 2140, y: 110, w: 230, h: 64, kind: "data", title: "Marketing Database", sub: "Briefs, past ads, videos, tests" },

        // Band 2: Time Filter + Agent 1 Rule Reader
        { id: "s1_cutoff", x: 240, y: 315, w: 236, h: 64, kind: "code", badge: "STEP 1 · CODE", title: "Time-Machine Data Filter", sub: "Hide reports after question date" },
        { id: "s2_ai_rules", x: 600, y: 315, w: 236, h: 68, kind: "ai", badge: "AI AGENT 1", title: "Rule Reader Agent", sub: "Reads text · Sees NO metrics yet" },
        { id: "s2_check_quote", x: 960, y: 315, w: 236, h: 64, kind: "code", badge: "CODE CHECK", title: "Verify Exact Quotes", sub: "Did AI copy real text & numbers?" },
        { id: "s2_dec_quote", x: 1320, y: 315, w: 204, h: 86, kind: "dec", title: "Quote Wrong or", sub: "Missing?" },
        { id: "s2_ai_retry", x: 1320, y: 460, w: 226, h: 64, kind: "ai", badge: "AI AGENT 1B", title: "Ask AI Once More", sub: "Show what failed · Retry quote" },
        { id: "s2_dec_twice", x: 1680, y: 460, w: 204, h: 86, kind: "dec", title: "Failed Both", sub: "Times?" },
        { id: "s2_stop", x: 2040, y: 460, w: 220, h: 62, kind: "stop", badge: "SAFETY LOCK", title: "Stop & Spend $0", sub: "Never spend if rules unread" },
        { id: "s2_bind", x: 1680, y: 315, w: 226, h: 62, kind: "code", badge: "CODE", title: "Lock Verified Rules", sub: "AI cannot invent restrictions" },

        // Band 3: Math + Agent 2 Vision
        { id: "s3_math", x: 240, y: 695, w: 236, h: 66, kind: "code", badge: "STEP 3 · CODE", title: "Code Does ALL the Math", sub: "Cost/order, profit, <=8% limit" },
        { id: "s4_dec_vis", x: 600, y: 695, w: 204, h: 86, kind: "dec", title: "Needs Image /", sub: "Video Check?" },
        { id: "s4_prep", x: 960, y: 630, w: 228, h: 62, kind: "code", badge: "CODE", title: "Cut Video Frames & Audio", sub: "Played scenes + crop top %" },
        { id: "s4_ai_vis", x: 1320, y: 630, w: 232, h: 68, kind: "ai", badge: "AI AGENT 2", title: "Vision Judge Agent", sub: "Checks image/video vs rule" },
        { id: "s4_dec_tie", x: 1680, y: 630, w: 204, h: 86, kind: "dec", title: "2+ Ads All Pass", sub: "or All Fail?" },
        { id: "s4_ai_pair", x: 2040, y: 630, w: 232, h: 68, kind: "ai", badge: "AI AGENT 2B", title: "Side-by-Side Vision", sub: "Compares versions together" },
        { id: "s4_ai_desc", x: 960, y: 785, w: 232, h: 66, kind: "ai", badge: "AI AGENT 2C", title: "Scene Describer Agent", sub: "Summarizes visuals for planner" },
        { id: "s4_failclosed", x: 2040, y: 785, w: 224, h: 60, kind: "stop", badge: "FAIL-CLOSED", title: "Missing Frame = Block", sub: "Never guess unseen media" },

        // Band 4: Draft + Agent 3 Planner / Repair / Escalate
        { id: "s5_draft", x: 240, y: 1065, w: 238, h: 66, kind: "code", badge: "STEP 5 · CODE", title: "Build Safe Draft Split", sub: "Rank winners, fit caps & A/B test" },
        { id: "s6_ai_plan", x: 600, y: 1065, w: 236, h: 68, kind: "ai", badge: "AI AGENT 3", title: "Plan Reviewer Agent", sub: "Picks ad order, tests & rationale" },
        { id: "s6_guard", x: 960, y: 1065, w: 234, h: 64, kind: "code", badge: "CODE GUARD", title: "Catch AI Mistakes", sub: "Blocked ad? Fake $? Missed test?" },
        { id: "s6_dec_err", x: 1320, y: 1065, w: 200, h: 86, kind: "dec", title: "Mistake", sub: "Caught?" },
        { id: "s6_ai_fix", x: 1320, y: 955, w: 226, h: 64, kind: "ai", badge: "AI AGENT 3B", title: "Plan Repair Agent", sub: "Tells AI what broke -> Try 2" },
        { id: "s6_ai_esc", x: 1680, y: 955, w: 230, h: 64, kind: "ai", badge: "AI AGENT 3C", title: "Stronger AI Escalation", sub: "Bigger model -> Try 3" },
        { id: "s6_fallback", x: 2040, y: 955, w: 228, h: 62, kind: "stop", badge: "SAFE FALLBACK", title: "Strip Fake Text / Draft", sub: "Drop bad prose or use Code Draft" },
        { id: "s6_final_usd", x: 1680, y: 1175, w: 236, h: 64, kind: "code", badge: "FINAL LOCK", title: "Code Sets Final $", sub: "Code computes every dollar + caps" },

        // Band 5: Audit & Output
        { id: "s7_output", x: 240, y: 1385, w: 228, h: 64, kind: "data", title: "Saved Plan & Trace", sub: "output.csv + full audit JSON" },
        { id: "s7_audit", x: 600, y: 1385, w: 242, h: 64, kind: "code", badge: "STEP 7 · AUDIT", title: "Independent 6-Layer Audit", sub: "Re-does math · Checks no leakage" },
        { id: "s7_reports", x: 960, y: 1385, w: 228, h: 64, kind: "data", title: "Verdict & Cost Reports", sub: "PASS / WARN / FAIL + token $" },
        { id: "s7_pack", x: 1320, y: 1385, w: 230, h: 62, kind: "code", badge: "PACKAGER", title: "Strip Secrets & Verify", sub: "No API keys · Clean dry-run" },
        { id: "s7_done", x: 1680, y: 1385, w: 224, h: 58, kind: "input", badge: "DELIVERED", title: "Ready Package & UI", sub: "campaign-desk.zip · Web Desk · Demo" }
      ],
      edges: [
        // Entry -> Step 1
        { from: "in_batch", to: "s1_cutoff", fromPort: "S", toPort: "N", label: "each request", tone: "main" },
        { from: "in_chat", to: "in_router", fromPort: "E", toPort: "W", label: "question", tone: "main" },
        { from: "in_router", to: "out_clarify", fromPort: "E", toPort: "W", label: "unclear / history", tone: "branch" },
        { from: "in_router", to: "s1_cutoff", fromPort: "S", toPort: "N", label: "ready to plan", tone: "yes", via: [[1130, 175], [400, 175], [400, 250], [240, 250]], labelPos: [760, 175] },
        { from: "data_files", to: "s1_cutoff", fromPort: "S", toPort: "E", label: "load records", tone: "data", dashed: true, via: [[2140, 232], [395, 232], [395, 315]], labelPos: [1300, 232] },

        // Step 1 -> Step 2
        { from: "s1_cutoff", to: "s2_ai_rules", fromPort: "E", toPort: "W", label: "question + notes", tone: "main" },
        { from: "s2_ai_rules", to: "s2_check_quote", fromPort: "E", toPort: "W", label: "extracted rules", tone: "main" },
        { from: "s2_check_quote", to: "s2_dec_quote", fromPort: "E", toPort: "W", label: "checked", tone: "main" },
        { from: "s2_dec_quote", to: "s2_bind", fromPort: "E", toPort: "W", label: "all valid", tone: "yes" },
        { from: "s2_dec_quote", to: "s2_ai_retry", fromPort: "S", toPort: "N", label: "fixable error", tone: "branch" },
        { from: "s2_ai_retry", to: "s2_dec_twice", fromPort: "E", toPort: "W", label: "re-check", tone: "main" },
        { from: "s2_dec_twice", to: "s2_stop", fromPort: "E", toPort: "W", label: "yes (unreadable)", tone: "stop" },
        { from: "s2_dec_twice", to: "s2_bind", fromPort: "N", toPort: "S", label: "no (recovered)", tone: "yes" },

        // Step 2 -> Step 3 -> Step 4
        { from: "s2_bind", to: "s3_math", fromPort: "S", toPort: "N", label: "verified rules", tone: "main", via: [[1680, 385], [2290, 385], [2290, 565], [240, 565]], labelPos: [1150, 565] },
        { from: "s3_math", to: "s4_dec_vis", fromPort: "E", toPort: "W", label: "candidates", tone: "main" },
        { from: "s4_dec_vis", to: "s5_draft", fromPort: "S", toPort: "N", label: "no visual rule", tone: "yes", via: [[600, 870], [240, 870]], labelPos: [420, 870] },
        { from: "s4_dec_vis", to: "s4_prep", fromPort: "N", toPort: "W", label: "ad has rule", tone: "branch", via: [[600, 630]], labelPos: [765, 630] },
        { from: "s4_dec_vis", to: "s4_ai_desc", fromPort: "S", toPort: "W", label: "needs ideas", tone: "branch", via: [[600, 785]], labelPos: [765, 785] },
        { from: "s4_prep", to: "s4_ai_vis", fromPort: "E", toPort: "W", label: "frames + audio", tone: "main" },
        { from: "s4_ai_vis", to: "s4_dec_tie", fromPort: "E", toPort: "W", label: "pass / fail", tone: "main" },
        { from: "s4_dec_tie", to: "s4_ai_pair", fromPort: "E", toPort: "W", label: "yes -> compare", tone: "branch" },
        { from: "s4_ai_pair", to: "s4_failclosed", fromPort: "S", toPort: "N", label: "if frame missing", tone: "stop" },
        { from: "s4_dec_tie", to: "s5_draft", fromPort: "S", toPort: "N", label: "verdicts ready", tone: "yes", via: [[1680, 870], [240, 870]], labelPos: [1180, 870] },
        { from: "s4_ai_pair", to: "s5_draft", fromPort: "S", toPort: "N", label: "joint result", tone: "yes", via: [[2210, 630], [2210, 870], [240, 870]], labelPos: [1880, 870] },
        { from: "s4_ai_desc", to: "s6_ai_plan", fromPort: "S", toPort: "N", label: "creative notes", tone: "data", dashed: true, via: [[960, 845], [600, 845]], labelPos: [780, 845] },

        // Step 5 -> Step 6
        { from: "s5_draft", to: "s6_ai_plan", fromPort: "E", toPort: "W", label: "safe draft", tone: "main" },
        { from: "s6_ai_plan", to: "s6_guard", fromPort: "E", toPort: "W", label: "AI plan", tone: "main" },
        { from: "s6_guard", to: "s6_dec_err", fromPort: "E", toPort: "W", label: "check", tone: "main" },
        { from: "s6_dec_err", to: "s6_final_usd", fromPort: "S", toPort: "W", label: "clean (Try 1)", tone: "yes", via: [[1320, 1175]], labelPos: [1480, 1175] },
        { from: "s6_dec_err", to: "s6_ai_fix", fromPort: "N", toPort: "S", label: "error found", tone: "branch" },
        { from: "s6_ai_fix", to: "s6_final_usd", fromPort: "S", toPort: "N", label: "fixed (Try 2)", tone: "yes", via: [[1500, 1005], [1500, 1120], [1680, 1120]], labelPos: [1500, 1055] },
        { from: "s6_ai_fix", to: "s6_ai_esc", fromPort: "E", toPort: "W", label: "still bad", tone: "branch" },
        { from: "s6_ai_esc", to: "s6_final_usd", fromPort: "S", toPort: "N", label: "fixed (Try 3)", tone: "yes" },
        { from: "s6_ai_esc", to: "s6_fallback", fromPort: "E", toPort: "W", label: "still bad", tone: "stop" },
        { from: "s6_fallback", to: "s6_final_usd", fromPort: "S", toPort: "E", label: "safe draft", tone: "stop", via: [[2040, 1175]], labelPos: [1910, 1175] },

        // Step 6 -> Step 7
        { from: "s6_final_usd", to: "s7_output", fromPort: "S", toPort: "N", label: "final row", tone: "data", via: [[1680, 1255], [240, 1255]], labelPos: [960, 1255] },
        { from: "s7_output", to: "s7_audit", fromPort: "E", toPort: "W", label: "inspect all", tone: "main" },
        { from: "s7_audit", to: "s7_reports", fromPort: "E", toPort: "W", label: "write", tone: "data" },
        { from: "s7_reports", to: "s7_pack", fromPort: "E", toPort: "W", label: "all pass", tone: "yes" },
        { from: "s7_pack", to: "s7_done", fromPort: "E", toPort: "W", label: "ship", tone: "yes" }
      ]
    },

    {
      id: "scenarios",
      tab: "2. Watch 5 Real Scenarios",
      width: 2240,
      height: 1000,
      hasSimulator: true,
      nodes: [
        { id: "w_start", x: 140, y: 170, w: 200, h: 58, kind: "input", badge: "INPUT", title: "Client Request", sub: "Budget + Goal + Question" },
        { id: "w_cutoff", x: 455, y: 170, w: 210, h: 62, kind: "code", badge: "STEP 1 · CODE", title: "Filter <= Question Date", sub: "No peeking at future reports" },
        { id: "w_a1", x: 775, y: 170, w: 216, h: 66, kind: "ai", badge: "AI AGENT 1", title: "Read Rules from Text", sub: "Finds caps, cities, visual rules" },
        { id: "w_verify", x: 1095, y: 170, w: 210, h: 62, kind: "code", badge: "CODE CHECK", title: "Verify Exact Quotes", sub: "Quote & numbers match source?" },
        { id: "w_a1_retry", x: 1095, y: 330, w: 216, h: 64, kind: "ai", badge: "AI AGENT 1B", title: "Retry Quote Once", sub: "Asked again with exact error" },
        { id: "w_stop_unread", x: 775, y: 330, w: 210, h: 60, kind: "stop", badge: "LOCK $0", title: "Withhold Budget ($0)", sub: "Safety: rules stayed unread" },

        { id: "w_math", x: 1415, y: 170, w: 216, h: 62, kind: "code", badge: "STEP 3 · CODE", title: "Compute Metrics & Limits", sub: "ROI, cost/order, <=8% guardrail" },
        { id: "w_vis_check", x: 1735, y: 170, w: 216, h: 66, kind: "ai", badge: "AI AGENT 2", title: "Vision Frame Judge", sub: "Checks video frames & audio" },
        { id: "w_vis_pair", x: 2055, y: 170, w: 216, h: 66, kind: "ai", badge: "AI AGENT 2B", title: "Side-by-Side Compare", sub: "When 2+ versions tie alone" },

        { id: "w_draft", x: 140, y: 580, w: 216, h: 64, kind: "code", badge: "STEP 5 · CODE", title: "Build Safe Code Draft", sub: "Best ads + A/B test feasibility" },
        { id: "w_a3", x: 460, y: 580, w: 216, h: 66, kind: "ai", badge: "AI AGENT 3", title: "AI Chooses & Explains", sub: "Priority order + rationale" },
        { id: "w_guard", x: 780, y: 580, w: 216, h: 64, kind: "code", badge: "CODE GUARD", title: "Check AI Output", sub: "Catches fake numbers / bad ads" },
        { id: "w_a3_fix", x: 780, y: 750, w: 216, h: 64, kind: "ai", badge: "AI AGENT 3B", title: "AI Repair (Try 2)", sub: "Fix flagged mistakes" },
        { id: "w_a3_esc", x: 1100, y: 750, w: 216, h: 64, kind: "ai", badge: "AI AGENT 3C", title: "Stronger AI (Try 3)", sub: "Escalated model retries" },
        { id: "w_fallback", x: 1420, y: 750, w: 216, h: 62, kind: "stop", badge: "FALLBACK", title: "Strip Fake Text / Draft", sub: "Never leak unverified numbers" },

        { id: "w_fill", x: 1100, y: 580, w: 216, h: 64, kind: "code", badge: "FINAL CODE", title: "Compute Final Dollars", sub: "Code sets exact $ + final caps" },
        { id: "w_audit", x: 1420, y: 580, w: 216, h: 64, kind: "code", badge: "STEP 7 · AUDIT", title: "6-Layer Verifier", sub: "Re-calculates & grades PASS" },
        { id: "w_done", x: 1740, y: 580, w: 216, h: 58, kind: "input", badge: "OUTPUT", title: "Verified Budget Plan", sub: "output.csv + Audit + Trace" },
        { id: "w_chat", x: 2060, y: 580, w: 216, h: 64, kind: "code", badge: "CHAT DESK", title: "Web Chat ('Ask')", sub: "Re-runs rules for 'What if $40?'" }
      ],
      edges: [
        { id: "ew_1", from: "w_start", to: "w_cutoff", fromPort: "E", toPort: "W", label: "1. load", tone: "main" },
        { id: "ew_2", from: "w_cutoff", to: "w_a1", fromPort: "E", toPort: "W", label: "2. text", tone: "main" },
        { id: "ew_3", from: "w_a1", to: "w_verify", fromPort: "E", toPort: "W", label: "3. check", tone: "main" },
        { id: "ew_4", from: "w_verify", to: "w_math", fromPort: "E", toPort: "W", label: "valid", tone: "yes" },
        { id: "ew_5", from: "w_verify", to: "w_a1_retry", fromPort: "S", toPort: "N", label: "bad quote", tone: "branch" },
        { id: "ew_6", from: "w_a1_retry", to: "w_math", fromPort: "E", toPort: "S", label: "fixed", tone: "yes", via: [[1260, 330], [1260, 240], [1415, 240]], labelPos: [1260, 285] },
        { id: "ew_7", from: "w_a1_retry", to: "w_stop_unread", fromPort: "W", toPort: "E", label: "failed 2x", tone: "stop" },
        { id: "ew_8", from: "w_math", to: "w_vis_check", fromPort: "E", toPort: "W", label: "visual rule", tone: "branch" },
        { id: "ew_9", from: "w_vis_check", to: "w_vis_pair", fromPort: "E", toPort: "W", label: "all tie", tone: "branch" },
        { id: "ew_10", from: "w_math", to: "w_draft", fromPort: "S", toPort: "N", label: "no visual rule", tone: "yes", via: [[1415, 445], [140, 445]], labelPos: [755, 445] },
        { id: "ew_11", from: "w_vis_pair", to: "w_draft", fromPort: "S", toPort: "N", label: "vision ready", tone: "yes", via: [[2055, 472], [140, 472]], labelPos: [1680, 472] },
        { id: "ew_12", from: "w_draft", to: "w_a3", fromPort: "E", toPort: "W", label: "draft", tone: "main" },
        { id: "ew_13", from: "w_a3", to: "w_guard", fromPort: "E", toPort: "W", label: "AI plan", tone: "main" },
        { id: "ew_14", from: "w_guard", to: "w_fill", fromPort: "E", toPort: "W", label: "clean", tone: "yes" },
        { id: "ew_15", from: "w_guard", to: "w_a3_fix", fromPort: "S", toPort: "N", label: "error", tone: "branch" },
        { id: "ew_16", from: "w_a3_fix", to: "w_a3_esc", fromPort: "E", toPort: "W", label: "still bad", tone: "branch" },
        { id: "ew_17", from: "w_a3_esc", to: "w_fallback", fromPort: "E", toPort: "W", label: "still bad", tone: "stop" },
        { id: "ew_18", from: "w_fallback", to: "w_fill", fromPort: "N", toPort: "S", label: "safe draft", tone: "stop", via: [[1420, 685], [1100, 685]], labelPos: [1260, 685] },
        { id: "ew_19", from: "w_fill", to: "w_audit", fromPort: "E", toPort: "W", label: "checked $", tone: "main" },
        { id: "ew_20", from: "w_audit", to: "w_done", fromPort: "E", toPort: "W", label: "PASS", tone: "yes" },
        { id: "ew_21", from: "w_chat", to: "w_done", fromPort: "W", toPort: "E", label: "delta", tone: "branch" }
      ],
      scenarios: [
        {
          id: "happy",
          label: "1. Clean Winner",
          steps: [
            { node: "w_start", edge: null, msg: "Client asks: 'Split $500 in Boston, keep uninstalls <= 8%.'" },
            { node: "w_cutoff", edge: "ew_1", msg: "Code hides any report published after the question date." },
            { node: "w_a1", edge: "ew_2", msg: "Agent 1 reads text rules (Boston only) — sees zero metrics." },
            { node: "w_verify", edge: "ew_3", msg: "Code confirms AI copied exact quotes and numbers." },
            { node: "w_math", edge: "ew_4", msg: "Code calculates CPA & 8% uninstall limit; eliminates losers." },
            { node: "w_draft", edge: "ew_10", msg: "No image/video rule -> skips Vision -> Code builds safe draft." },
            { node: "w_a3", edge: "ew_12", msg: "Agent 3 ranks winning ads and writes plain-English rationale." },
            { node: "w_guard", edge: "ew_13", msg: "Code Guard checks: zero fake numbers, zero blocked ads." },
            { node: "w_fill", edge: "ew_14", msg: "Code computes exact final $500 split." },
            { node: "w_audit", edge: "ew_19", msg: "Independent 6-Layer Verifier re-computes math and passes it." },
            { node: "w_done", edge: "ew_20", msg: "Final verified plan saved to output.csv!" }
          ]
        },
        {
          id: "vision",
          label: "2. Video Rule + Side-by-Side",
          steps: [
            { node: "w_start", edge: null, msg: "Client note requires: 'Video must show product demo with audio.'" },
            { node: "w_cutoff", edge: "ew_1", msg: "Code loads only deliveries & video playback windows <= cutoff." },
            { node: "w_a1", edge: "ew_2", msg: "Agent 1 extracts the visual requirement from the booking note." },
            { node: "w_verify", edge: "ew_3", msg: "Code verifies quote and binds the creative condition." },
            { node: "w_math", edge: "ew_4", msg: "Code confirms metrics pass -> flags placement as needing Vision." },
            { node: "w_vis_check", edge: "ew_8", msg: "Agent 2 inspects played video frames + ffmpeg audio check." },
            { node: "w_vis_pair", edge: "ew_9", msg: "2 ads in same city both passed alone -> Agent 2b compares side-by-side!" },
            { node: "w_draft", edge: "ew_11", msg: "Winner passes into Code's safe draft allocation." },
            { node: "w_a3", edge: "ew_12", msg: "Agent 3 writes recommendation citing exact video timestamps." },
            { node: "w_fill", edge: "ew_14", msg: "Code locks final dollars -> Auditor passes -> Output saved!" }
          ]
        },
        {
          id: "hallucination",
          label: "3. AI Invents Fake Number",
          steps: [
            { node: "w_draft", edge: null, msg: "Code builds safe draft ($300 Ad A, $200 Ad B)." },
            { node: "w_a3", edge: "ew_12", msg: "Agent 3 accidentally writes '$999 profit' not present in input." },
            { node: "w_guard", edge: "ew_13", msg: "Code Guard scans every number -> catches ungrounded '$999'!" },
            { node: "w_a3_fix", edge: "ew_15", msg: "Agent 3b (Repair) tries once with the error list." },
            { node: "w_a3_esc", edge: "ew_16", msg: "Still broken -> Escalates to stronger AI model (Agent 3c)." },
            { node: "w_fallback", edge: "ew_17", msg: "Still bad -> Code strips invented prose and keeps safe Draft!" },
            { node: "w_fill", edge: "ew_18", msg: "Code computes exact safe $300 / $200 amounts." },
            { node: "w_done", edge: "ew_20", msg: "Zero fake numbers ever reach output.csv!" }
          ]
        },
        {
          id: "unread",
          label: "4. Safety Lock ($0 Spent)",
          steps: [
            { node: "w_start", edge: null, msg: "Booking note contains strict cap in tricky wording." },
            { node: "w_cutoff", edge: "ew_1", msg: "Code loads active note as of the cutoff date." },
            { node: "w_a1", edge: "ew_2", msg: "Agent 1 paraphrases instead of copying exact quote." },
            { node: "w_verify", edge: "ew_3", msg: "Code Quote Verifier rejects the paraphrased rule." },
            { node: "w_a1_retry", edge: "ew_5", msg: "Agent 1b gets 1 retry to return verbatim quote & numbers." },
            { node: "w_stop_unread", edge: "ew_7", msg: "Failed twice -> Safety Lock withholds $0 so restricted ad is never funded!" }
          ]
        },
        {
          id: "chat",
          label: "5. Web Chat ('What if $40?')",
          steps: [
            { node: "w_chat", edge: null, msg: "User opens Web Desk and asks: 'What if budget is $40 instead?'" },
            { node: "w_cutoff", edge: null, msg: "Code patches budget to $40 and reuses exact same cutoff rules." },
            { node: "w_math", edge: null, msg: "Code recalculates winners within $40 (offline = $0 LLM cost!)." },
            { node: "w_fill", edge: null, msg: "Code updates allocations + checks against conversational invariants." },
            { node: "w_done", edge: "ew_21", msg: "Shows new plan side-by-side with before/after difference!" }
          ]
        }
      ]
    },

    {
      id: "project_map",
      tab: "3. Project Map (AI vs Code + 4 Apps)",
      width: 2040,
      height: 940,
      bands: [
        { y: 20, h: 278, label: "WHO DOES WHAT? (THE GOLDEN SPLIT)", tone: "ai" },
        { y: 318, h: 280, label: "THE 4 WAYS PEOPLE RUN THIS PROJECT", tone: "input" },
        { y: 618, h: 295, label: "SHARED OUTPUTS & SAFETY GUARANTEES", tone: "code" }
      ],
      nodes: [
        { id: "m_ai1", x: 250, y: 155, w: 240, h: 66, kind: "ai", badge: "AI JOB 1", title: "Read Messy English", sub: "Extracts caps, cities & deadlines" },
        { id: "m_ai2", x: 560, y: 155, w: 240, h: 66, kind: "ai", badge: "AI JOB 2", title: "Look at Images & Videos", sub: "Checks visual rules & describes ads" },
        { id: "m_ai3", x: 870, y: 155, w: 240, h: 66, kind: "ai", badge: "AI JOB 3", title: "Pick Order & Explain Why", sub: "Writes test ideas & plain rationale" },

        { id: "m_c1", x: 1250, y: 155, w: 240, h: 66, kind: "code", badge: "CODE JOB 1", title: "Enforce Date Cutoff", sub: "Zero future data leakage" },
        { id: "m_c2", x: 1560, y: 155, w: 240, h: 66, kind: "code", badge: "CODE JOB 2", title: "Compute ALL Dollars & %", sub: "AI never calculates any number" },
        { id: "m_c3", x: 1860, y: 155, w: 240, h: 66, kind: "code", badge: "CODE JOB 3", title: "Verify Quotes & Fake $", sub: "Retry, escalate, or block safely" },

        { id: "a_batch", x: 250, y: 458, w: 240, h: 66, kind: "input", badge: "APP 1", title: "Batch Planner (CLI)", sub: "Runs all 500 client requests" },
        { id: "a_desk", x: 750, y: 458, w: 240, h: 66, kind: "input", badge: "APP 2", title: "Campaign Desk & Ask", sub: "Interactive web UI & chat" },
        { id: "a_eval", x: 1250, y: 458, w: 240, h: 66, kind: "code", badge: "APP 3", title: "Independent Evaluator", sub: "Re-checks every answer + self-test" },
        { id: "a_pack", x: 1750, y: 458, w: 240, h: 66, kind: "code", badge: "APP 4", title: "Packager & Demo Builder", sub: "Builds clean ZIP + static HTML demo" },

        { id: "o_csv", x: 250, y: 765, w: 240, h: 64, kind: "data", title: "output.csv + Traces", sub: "500 plans + exact evidence IDs" },
        { id: "o_chat", x: 750, y: 765, w: 240, h: 64, kind: "data", title: "Instant What-If Answers", sub: "Offline $0 replay or live AI mode" },
        { id: "o_eval", x: 1250, y: 765, w: 240, h: 64, kind: "data", title: "Scorecard & Cost Report", sub: "PASS/WARN/FAIL + tokens used" },
        { id: "o_zip", x: 1750, y: 765, w: 240, h: 64, kind: "data", title: "campaign-desk.zip & HTML UI", sub: "Secret-free, tested from clean dir" }
      ],
      edges: [
        { from: "m_ai1", to: "m_c3", fromPort: "N", toPort: "N", label: "quotes checked", tone: "code", via: [[250, 75], [1860, 75]], labelPos: [1055, 75] },
        { from: "m_ai3", to: "m_c2", fromPort: "S", toPort: "S", label: "code computes $", tone: "yes", via: [[870, 232], [1560, 232]], labelPos: [1405, 232] },
        { from: "m_c1", to: "a_batch", fromPort: "S", toPort: "N", label: "feeds all runs", tone: "data", dashed: true, via: [[1250, 275], [250, 275]], labelPos: [750, 275] },
        { from: "a_batch", to: "o_csv", fromPort: "S", toPort: "N", label: "writes", tone: "data" },
        { from: "o_csv", to: "a_desk", fromPort: "E", toPort: "S", label: "browse & replay rules", tone: "branch", via: [[500, 765], [500, 560], [750, 560]], labelPos: [500, 650] },
        { from: "a_desk", to: "o_chat", fromPort: "S", toPort: "N", label: "saves thread", tone: "data" },
        { from: "o_csv", to: "a_eval", fromPort: "S", toPort: "S", label: "audits", tone: "main", via: [[250, 855], [1030, 855], [1030, 560], [1250, 560]], labelPos: [1030, 675] },
        { from: "a_eval", to: "o_eval", fromPort: "S", toPort: "N", label: "writes", tone: "data" },
        { from: "o_eval", to: "a_pack", fromPort: "E", toPort: "S", label: "verifies", tone: "yes", via: [[1520, 765], [1520, 560], [1750, 560]], labelPos: [1520, 650] },
        { from: "a_pack", to: "o_zip", fromPort: "S", toPort: "N", label: "packages", tone: "data" }
      ]
    }
  ]
};

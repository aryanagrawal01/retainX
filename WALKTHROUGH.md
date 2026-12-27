Complete Walkthrough — First-Time Use of RetainX

## 0. Access the app

- **Local:** `streamlit run ui/Home.py` -> http://localhost:8501
- **Docker:** `docker compose up --build` -> http://localhost:8501
- **Demo data:** `python scripts/seed_demo_data.py` populates a full working
  organization (600 customers, all 5 event streams, a trained + promoted
  churn model, a trained + promoted CLV model, scored predictions, a
  revenue-risk snapshot, recommendations, and one campaign carried through
  to recorded outcomes) in one command, so you can walk through every step
  below immediately instead of starting from an empty database.

---

## Step 1 — Sign in / Register

**What you see:** A centered page, title "📈 RetainX", caption "Predict
Churn. Preserve Revenue. Drive Growth.", and three tabs: **"Sign in"**,
**"Create organization"**, **"Join with invitation."**

**What to do:** Click **"Create organization,"** fill in Organization
name, Your full name, Work email, Password (minimum 10 characters), click
**"Create organization."**

**Expected result:** You're signed in immediately as that organization's
first Admin and land on the workspace shell (sidebar shows your org name
and role; main area shows a System Health readiness panel and a
"Change password" expander).

---

## Step 2 — Team (👥 Team, Admin only)

**What you see:** An "Invite a team member" form (Email, Role dropdown)
and a Members list below it.

**What to do:** Invite a teammate with a role (Admin / Executive /
Analyst / Campaign Manager / Read-only); click **"Create invitation."**

**Expected result:** A one-time invitation token is shown (only once —
share it with the invitee, who redeems it under "Join with invitation" on
the sign-in page). Existing members can have their role changed via a
dropdown next to their name, or be deactivated.

---

## Step 3 — Import (📥 Import customer data)

**What you see:** A file uploader for CSV/XLSX.

**What to do:** Upload a customer file (or one of the five event files —
transactions, usage, tickets, payments, NPS — each imported the same way
under its own entity type), then click **"Preview & map columns,"** review
the suggested column mapping, then click **"Validate."**

**Expected result:** A validation report shows total/valid/invalid row
counts and any row-level errors. If the file clears the validity
threshold, executing the import upserts customers by external id (or
inserts events) inside one transaction, and the job's status moves
through `pending → validating → importing → completed` (or
`partially_completed`/`failed` with a downloadable error report). Check
**🗂️ Import jobs** afterward to see the full job history and each job's
automatic data-quality profile.

---

## Step 4 — Features (🧮 Feature engineering)

**What you see:** A list of the `fs_v1` feature registry's definitions,
and a "compute" action.

**What to do:** Run the feature computation for the org.

**Expected result:** A versioned `FeatureSnapshot` is produced per
customer from the imported events — 27 leakage-safe, as-of features.
Every downstream analytical engine (health, segmentation, churn, CLV)
reads from these snapshots rather than recomputing anything itself.

---

## Step 5 — Customer health (❤️ Customer health)

**What you see:** An org-wide health-score distribution and, per pillar,
the configurable weights (tunable under **⚙️ Settings** by an Admin).

**What to do:** Run health scoring.

**Expected result:** Every customer gets a 0–100 composite score across
nine weighted pillars, bucketed into bands, with history tracked over
time so you can see a customer's health trend later in Customer 360.

---

## Step 6 — Segments (🧩 Customer segments)

**What you see:** Three schemes, each with its own **"Run \<scheme\>"**
button: RFM, Value tiers, Behavioral (K-Means).

**What to do:** Click "Run" for a scheme.

**Expected result:** Every customer gets exactly one membership per
scheme (RFM: 10 named segments from R/F/M scores; Value tiers:
rank-based Platinum/Gold/Silver/Bronze; Behavioral: deterministic,
silhouette-selected K-Means clusters), replacing any prior run.

---

## Step 7 — Churn models (🤖 Churn models) and predictions (🎯 Churn predictions)

**What you see (Models):** A **"Train"** action and a version history
table once models exist, each with metrics (ROC-AUC, etc.) and a
**"Promote v\<N\> to production"** button.

**What to do:** Train a model (needs enough labeled history — see
Limitations if this errors on a small/fresh dataset), then promote the
version you want live. Then go to **🎯 Churn predictions** and click
**"Run batch scoring."**

**Expected result:** Exactly one production model per org (enforced by a
database constraint); scoring reads each customer's *latest stored*
feature snapshot (never recomputed) and persists an append-only,
idempotent prediction — probability, predicted class, risk band — with a
per-customer view and an org-level distribution/at-risk queue.

---

## Step 8 — Root cause, CLV, and revenue at risk

**What you see:** On any customer's page (👤 Customers, drilling into a
profile), a **"Top drivers"** line naming the reason codes behind their
churn risk. On **💰 Customer lifetime value**, a **"Train CLV model"**
button, then **"Run CLV prediction."** On **📉 Revenue at risk**, a
**"Compute revenue-at-risk snapshot"** button.

**What to do:** Train + promote a CLV model, run CLV prediction, then
compute a revenue-at-risk snapshot.

**Expected result:** Every churn prediction already carries a
deterministic, SHAP-style attribution (no `shap` package — computed from
scratch) mapped to a 6-code business taxonomy. CLV predicts 12-month
forward revenue (with a heuristic fallback for cold start). The
revenue-at-risk snapshot aggregates MRR/ARR exposure org-wide with
region/product/segment/band breakdowns, trend history, and a
dollar-ranked at-risk queue — this is also the trigger point for a
**critical-risk notification** to Admins/Executives if enough customers
land in the critical band (check **🔔 Notifications** afterward).

---

## Step 9 — Recommendations (🎯 Retention recommendations) and Business Rules (⚖️ Business rules)

**What you see:** A **"Run batch generation"** button; per-customer,
ranked recommendation cards with a plain-language rationale once
generated.

**What to do:** Click "Run batch generation." Optionally visit
**⚖️ Business rules** first (Admin) to add a guardrail (block / cap
discount / require approval / escalate) — three defaults are seeded
automatically the first time recommendations run for an org.

**Expected result:** Every at-risk customer with a churn prediction gets
up to 3 ranked candidates (reason-code → action affinity, Bayesian-smoothed
success probability × retention value minus cost), filtered through
whatever business rules are active, with every rule match recorded.
Accept or dismiss each one; regenerating supersedes the previous batch.

---

## Step 10 — Campaigns (📣 Campaigns)

**What you see:** A **"Create campaign"** form (name, action, budget, cost
per customer, cohort filter).

**What to do:** Create a campaign, then **submit it for approval**
(moves to pending-approval — an Admin/Executive gets notified and can
approve or reject it), then **activate** the approved campaign, then
record contact/delivery/outcome (retained/churned/excluded) per member,
individually or in bulk.

**Expected result:** Activation freezes each member's churn probability
and MRR as a baseline at that exact instant. A recorded outcome updates
the action's Bayesian success rate (read by the *next* recommendation
run) and, on a confirmed churn, labels the customer for the *next* churn
model retraining run — both in the same transaction the outcome was
recorded, closing the loop with no separate labels table. Realized
performance (retained/churned counts, lift, ROI, cost per retained) is
visible on the campaign's own page.

---

## Step 11 — ROI Simulator (📊 ROI Simulator)

**What you see:** An action + cohort-filter form and a **"Simulate"**
button.

**What to do:** Pick an action and cohort filter, click "Simulate," then
optionally **"Save scenario"** and later **"Convert to draft campaign."**

**Expected result:** Pessimistic/expected/optimistic bands for cost,
customers retained, revenue saved, net gain, ROI %, and break-even
uplift — uplift defaults from the action's historical effectiveness data
or an explicit override. Converting a saved scenario to a campaign
carries the action, cohort filter, and cost per customer over, seeding
the budget from the scenario's expected cost.

---

## Step 12 — Dashboards (🧭 Executive Dashboard / 🔬 Analyst Dashboard)

**What you see (Executive):** Caption "Org-wide business health, at a
glance," followed by revenue-at-risk trend, a churn summary, health
distribution, top root causes, active-campaign ROI, and — captioned
"Customers with the most dollars at risk — start here" — a dollar-ranked
focus queue.

**What you see (Analyst):** Caption "Cohort explorer, segment analytics,
model performance, and data quality," with a filterable/exportable
customer cohort, segment analytics, model performance across versions,
and the latest data-quality profile.

**What to do:** Just browse — every number here is a direct read of a
computation an earlier step already made and stored; nothing is computed
fresh for display.

---

## Step 13 — Customer 360 (inside 👤 Customers)

**What you see:** Drilling into any customer shows their profile, health
trend, churn probability with top drivers, CLV method/estimate, a merged
event timeline across all 5 event streams, current recommendations, and
full campaign history.

**What to do:** Pick any customer from the list and open their profile.

**Expected result:** A complete, single-page view of everything the
platform knows about that one customer.

---

## Step 14 — Copilot (🤖 AI Business Copilot)

**What you see:** A chat input: "Ask about revenue at risk, churn
drivers, campaigns, health, CLV...", plus a "Supported questions"
expander listing all 7 intents with an example + description each.

**What to do:** Ask something like *"How much revenue is at risk?"* or
*"What's driving churn?"*

**Expected result:** A grounded answer with a "Sources" expander showing
the exact metric name and computation timestamp it was read from — this
is verified behavior, not aspirational: asking this exact question
against a real seeded deployment returned *"Revenue at risk is $106,721
MRR ($1,280,647 ARR)"* directly from the stored snapshot. Ask something
off-topic (e.g. "what's the weather today?") and you'll get an honest "I
can't answer that from available data" instead of a guess — there is no
LLM behind this at all; it's a deterministic keyword matcher over exactly
7 fixed intents.

---

## Step 15 — Notifications, Reports, Audit Logs, System Health

- **🔔 Notifications:** every critical-risk snapshot, campaign approval
  request, import completion/failure, and model retraining fires a
  notification to the relevant role(s). Mark one or all as read.
- **📄 Reports:** generate an Executive Summary, Board Report, Campaign
  Report, or Customer Report as a PDF; browse and re-download anything in
  the library below the generate form.
- **📜 Audit logs** (Admin): every action, filterable, exportable to CSV.
- **🩺 System Health** (Admin): live operational counters (logins,
  imports, scoring runs, prediction latency, Copilot answer/cannot-answer
  ratio, business-rule blocks) aggregated over a selectable rolling
  window.

---

## Step 16 — Settings (⚙️ Settings, Admin)

**What you see:** Health-pillar weights and risk-band thresholds, each
with a **"Save weights"** / **"Save thresholds"** button (Admin only —
other roles see the same values read-only).

**What to do:** Adjust a weight or threshold and save.

**Expected result:** The next health-scoring or scoring run picks up the
new configuration; nothing recomputes retroactively on its own.

---

One thing to know if you're using a free-tier cloud deployment (e.g.
Render's free plan): the web service has no persistent disk, so anything
uploaded or generated — imports, trained models, PDF reports — is lost on
the next redeploy or restart. For a persistent experience, run it locally
or on a paid tier with a disk attached (see `render.yaml`'s header
comment and the README's Deployment section).

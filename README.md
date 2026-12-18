# PLANTHRU · Plan readiness

PLANTHRU tells a planner how much of this month's production plan will actually get built, in ₹ and as a share of the plan.
It also lists what to chase first (POs to approve or raise, suppliers to chase) and how many points each action adds.

## Setup

You only need **Docker Desktop**: no Node, Python or Postgres on your machine. Ports: **8080** (the app) and **8000** (the API); Postgres is not published.

1. Put the data pack in `./data` (it is not in git):

   ```
   data/
     tables/   all the CSV files (production_plan.csv, purchase_orders.csv, receipts.csv, ...)
     bonus/    value_chain_inbox.csv
   ```

2. Start everything (Postgres, the API and the web app):

   ```
   docker compose up --build
   ```

3. Open **http://localhost:8080**.

**How long it takes** (timed from a clean start, `docker compose down -v` then `docker compose up --build`, on a laptop with the base images already downloaded): the app opens in about **10 seconds** and is usable right away (December's score is ready at about 15 seconds). The main dates fill in over about **75 seconds**. Restarts are instant after that, because results are kept in Postgres. A new as-of date takes about **25 seconds** the first time, and the page shows "Working out December as of …" meanwhile. The first build downloads the base images (Postgres, Python, Node, nginx), so add the time those take on your connection.

The API is also on http://localhost:8000 (e.g. `/api/health`).

## Tests

Backend (with the stack running):

```
docker compose exec api python -m pytest -q
```

Frontend type check and tests, one command (no Node needed on your machine):

```
docker compose run --rm --build web-test
```

## Folder map

```
backend/
  app/            FastAPI app: API routes, caching, data-quality checks
  app/engine/     the score engine (Monte Carlo over supplier and approval history, as-of leakage gate)
  scripts/        back-test and diagnosis scripts (python -m scripts.<name>)
  tests/          pytest
frontend/
  src/pages/      one file per screen: Month, Orders, Order, Chase list, Can we trust this?, Inbox
  src/components/ shared pieces (top bar, flow chart, charts, what-if, navigation)
  src/lib/        API client and number/date formatting (with vitest tests)
data/             the data pack (not in git)
01_PARAMETERS.md  every parameter the engine uses and where it comes from
02_DATA_NOTES.md  data problems found and how each is handled
03_BACKTEST.md    back-test: how it was run, results, what changed because of it
docker-compose.yml
```

## How to use it in 1 minute

1. **Open December.** Click **December** in the top bar. **As of** shows the date the score uses; change it to see the plan as it looked on an earlier day.
2. **Read the score.** The top bar shows the **plan readiness score** (the share of December's plan value that will get built in the month), what holds it back most, and the #1 thing to chase. The December card below gives the same in ₹: built of planned, and at risk in December.
3. **Click the top chase item.** In the top bar, click the item under **Chase first (overall #1)**. It opens the order it is for (e.g. SO-168), with that order's actions. The full ranked list is under **Chase list**, and **Why** on any row shows the reasoning. **Pick the best 5 together** there works out the 5 actions that add most as a set (about 20 seconds).
4. **Find and step through orders.** Click **Orders**. The search box above the orders table (**Search order, customer or product**) filters the list, and the title counts what is shown (e.g. "All orders · 30 in December · most at risk first"). Click a row to open it. On the order page, the bar at the top has a **find order…** box (order number or customer), **‹ previous** / **next ›**, and **Order [ N ] of M in the December list**: type a position and press Enter to jump to it.
5. **Try the what-if.** On the order page, click **What if** next to an action. It shows how the order and the month's score change if that action is done today. Under a plan line you can also pick a date a part arrives.
6. **Open the inbox and pick an owner.** Click **Inbox**. Under **Which owner has the most**, click a name. The problem list below filters to that person's open problems, which you can group by customer, supplier or stage.

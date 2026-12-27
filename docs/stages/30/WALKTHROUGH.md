# Offline walkthrough

The group is fictional and the data is synthetic. **None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated.** Everything runs on your computer with Python 3.11 or newer. It needs no internet, account or key.

You will read one board page, follow a total down to its records, challenge a saving, and see the open version stop counting. Allow about ten minutes.

## Start

From the repository folder. The page reads the saved files of the other stages, which are in the repository. The second command stops before anybody has recommended anything.

```powershell
python -m meridian reset
```

```powershell
python -m meridian demo --stage 30 --fresh
```

```powershell
python -m meridian serve
```

When a step names a person, open http://localhost:8023/board, pick them under **Viewing as** and press **Switch**. Then open the address in the step. The first time, the page
says **You cannot open this**. The menu is there all the same. After each button, press **Show the updated page**.

## 1. Read the page (2 minutes)

As **Chief AI Officer**, open http://localhost:8023/board. The answer comes first, then who disagrees. This year's outlook is $91,736,700, and that is $8,178,900 more than before the cut and the price rise.
The five-year value is $10,996,875 less. The page **Compare** shows the part of each. Two lines are not up for approval, and each says why.

## 2. Follow a total (1 minute)

Press **Outlook for the year, after both shocks**. Five records add up to the figure. At the bottom you see the options that were not chosen. Stopping all AI spending gives the best single year.

## 3. Recommend it (1 minute)

Go back to http://localhost:8023/board, write a reason under **Recommend this page** and press **Recommend**. Open http://localhost:8023/board/version/1. You see no button, because the board decides.

## 4. Challenge a saving (2 minutes)

As **Board chair**, open http://localhost:8023/board/headline/H-09. The total is $1,150,000. One invoice is for FY2026. Choose **FIN-300002**, write "The invoice is from last year" and press **Challenge**. Now open
http://localhost:8023/board/version/1 and try to approve. The app refuses, because the CFO has not answered.

## 5. Withdraw it (1 minute)

As **Group CFO**, open http://localhost:8023/board/headline/H-09, write what you found and press **Answer**. The app does not accept "The saving stands" for an invoice of another year. The total is $730,000. The invoice is still there, under **On record, and not counted**.

## 6. A new version (2 minutes)

As **Chief AI Officer**, open http://localhost:8023/board. Version 1 no longer counts. Recommend again. As **Board chair**, open http://localhost:8023/board/version/2, write what you checked and press **Approve**.
Version 1 stays readable.

## 7. The same data for 13 roles (1 minute)

Open http://localhost:8023/board/role/cfo and http://localhost:8023/board/role/legal. The dataset ID and the gaps are the same.

![The board page: the recommendation, who disagrees, and the three key figures.](screenshots/home.png)

## Reset

Press Ctrl+C, then run `python -m meridian reset` and `python -m meridian demo`. That plays every stage and gives the same files each time. For the stress cases (a challenged saving, a model that
retires, a demand for full automation), run `python -m meridian scenarios`. For the local audit, run `python -m meridian audit`.

## If something goes wrong

| You see | Do this |
|---|---|
| "Stage 30 has already run on this database" | Run the start commands again from `reset` |
| "No recommendation is possible" | Stage 21's or 27's files are missing. Run `python -m meridian reset` and `python -m meridian demo` |
| "You cannot open this" | Switch to the person named in the step |
| The port is in use | Add `--port 8030` to `serve`, and use that number in the address |

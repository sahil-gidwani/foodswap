# Coverage pilot

**PASS**: 24 of 24 drafts (100%) have ≥20 eligible and ≥5 improving on every goal (needed: 75%). Passing drafts per category: beverages 6, cereal 6, snacks 6, yogurt 6 (needed: 3 each).

Live Open Food Facts data, snapshot date 2026-11-30; snapshots in `eval/pilot/snapshots/`. Rerun with `python -m foodswap.pilot`, or `--replay` to recompute from the snapshots.

Eligible counts are out of the fetched pool (up to 100 products of the reference's most specific category, widened if fewer than 20 come back). Improving means strictly better than the reference on every goal; a draft without goals counts every eligible product.

| Draft | Reference | Request | Fetched | Eligible | Improving (per goal) | UNKNOWN rate | Pass |
|---|---|---|---|---|---|---|---|
| C01 | Honey Nut Cheerios `0016000169685` | a similar cereal with less sugar and no peanuts | 95 | 76 | 59 (sugar 59) | peanuts 15% | yes |
| C02 | Frosted Flakes `0041192100437` | less sugar and more fiber | 100 | 100 | 89 (sugar 93, fiber 95) | – | yes |
| C03 | Froot Loops `0041192100338` | under 6 g sugar | 84 | 21 | 21 | – | yes |
| C04 | Raisin Bran `0041192102110` | no tree nuts, no milk, less sodium | 99 | 64 | 42 (sodium 42) | tree nuts 15%, milk 18% | yes |
| C05 | Cheerios `0016000275263` | without high fructose corn syrup, less saturated fat | 95 | 79 | 64 (satfat 64) | – | yes |
| C06 | Special K original `0032000016170` | under 400 mg sodium, no soy | 100 | 39 | 39 | soybeans 15% | yes |
| Y01 | Chobani, greek low-fat yogurt, vanilla chocolate chunk blended `0894700010458` | less sugar, more protein | 100 | 100 | 73 (sugar 87, protein 77) | – | yes |
| Y02 | Yoplait original low fat yogurt `0070470403915` | under 10 g sugar, without gelatin | 100 | 43 | 43 | – | yes |
| Y03 | Activia `0036632035769` | no artificial sweeteners, less sugar | 100 | 47 | 33 (sugar 33) | – | yes |
| Y04 | Oikos Triple Zero Blended Greek Yogurt Vanilla `0036632019448` | without sucralose, more protein | 99 | 58 | 12 (protein 12) | – | yes |
| Y05 | Yoplait Simply Go-Gurt Strawberry Yogurt 8 Count `0070470137674` | less sugar, no carrageenan | 100 | 49 | 44 (sugar 44) | – | yes |
| Y06 | Dannon, light&fit, nonfat yogurt, cherry vanilla `0036632006271` | no aspartame, under 100 calories | 100 | 37 | 37 | – | yes |
| S01 | Nacho Cheese Flavored Doritos `0028400516464` | no milk, less sodium | 99 | 48 | 36 (sodium 36) | milk 15% | yes |
| S02 | Lays classic potato chips `0028400043939` | less saturated fat, less sodium | 100 | 100 | 48 (satfat 59, sodium 68) | – | yes |
| S03 | Tostitos Original Restaurant Style Tortilla Chips `0028400063999` | no wheat, under 500 mg sodium | 100 | 39 | 39 | wheat 18% | yes |
| S04 | Goldfish Cheddar `0014100085478` | no palm oil, more fiber | 99 | 72 | 46 (fiber 46) | – | yes |
| S05 | Ritz Crackers the original `0044000031114` | no sesame, no soy, less saturated fat | 98 | 47 | 42 (satfat 42) | sesame 6%, soybeans 3% | yes |
| S06 | Pringles, potato crisps, original, original `0038000845208` | no milk, no wheat, more fiber | 100 (widened) | 28 | 15 (fiber 15) | milk 13%, wheat 15% | yes |
| D01 | Coca-Cola `5449000000996` | no sugar | 99 | 47 | 47 (sugar 47) | – | yes |
| D02 | Gatorade Thirst Quencher Lemon-Lime `0052000135152` | less sugar, no artificial sweeteners | 99 | 67 | 20 (sugar 20) | – | yes |
| D03 | No pulp 100% reduced acid orange juice with calcium & vitamin a & c `0048500202814` | less sugar, fewer calories | 99 | 99 | 54 (sugar 65, kcal 57) | – | yes |
| D04 | Dark Chocolate Almond Milk, Single Serve Bottles `0025293004092` | no tree nuts, no soy, more protein | 99 | 38 | 22 (protein 22) | tree nuts 9%, soybeans 14% | yes |
| D05 | Diet snapple peach tea `0076183202074` | under 5 g sugar, without sucralose | 99 | 22 | 22 | – | yes |
| D06 | Starbucks, frappuccino, chilled coffee drink, mocha coconut `0012000044786` | no milk, less sugar | 98 | 42 | 37 (sugar 37) | milk 40% | yes |

## Missing nutrient values in the fetched pools

| Draft | kcal | sugar | satfat | sodium | fiber | protein |
|---|---|---|---|---|---|---|
| C01 | 12% | 12% | 12% | 12% | 14% | 80% |
| C02 | 8% | 1% | 8% | 1% | 1% | 66% |
| C03 | 13% | 13% | 13% | 13% | 13% | 89% |
| C04 | 25% | 10% | 25% | 10% | 10% | 46% |
| C05 | 14% | 13% | 14% | 13% | 15% | 80% |
| C06 | 8% | 1% | 8% | 1% | 1% | 66% |
| Y01 | 5% | 4% | 5% | 4% | 10% | 5% |
| Y02 | 14% | 13% | 14% | 13% | 25% | 17% |
| Y03 | 14% | 13% | 14% | 13% | 25% | 17% |
| Y04 | 5% | 4% | 5% | 4% | 10% | 5% |
| Y05 | 14% | 13% | 14% | 13% | 25% | 17% |
| Y06 | 14% | 13% | 14% | 13% | 25% | 17% |
| S01 | 7% | 7% | 7% | 7% | 10% | 77% |
| S02 | 7% | 7% | 7% | 7% | 13% | 84% |
| S03 | 7% | 7% | 7% | 7% | 10% | 77% |
| S04 | 5% | 5% | 5% | 5% | 6% | 87% |
| S05 | 5% | 5% | 5% | 5% | 6% | 87% |
| S06 | 15% | 9% | 15% | 9% | 14% | 85% |
| D01 | 13% | 13% | 13% | 13% | 64% | 13% |
| D02 | 9% | 9% | 9% | 9% | 51% | 9% |
| D03 | 8% | 8% | 8% | 8% | 20% | 8% |
| D04 | 8% | 8% | 8% | 8% | 12% | 8% |
| D05 | 21% | 21% | 21% | 21% | 54% | 21% |
| D06 | 21% | 21% | 22% | 19% | 37% | 21% |

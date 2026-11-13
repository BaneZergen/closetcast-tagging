# ClosetCast Project Context

Background for any chat in this project. Built from the team plan, the team checklist, and the course guide, as of Nov 12, 2026.

## Course and requirements

- **Course:** BUS AN 517, ML/AI Methods & Applications, UW Foster MSBA. Instructor Prof. Farah Abdallah (slides list her as Akoum).
- **Team:** Zane Bergen, Nhung, Vy Doan, Pei Chun, Liuling.
- **Hand-ins:** a working product (app link or repo), an evaluation (the metric driving the decision, and how the 5 phases of training, validation, and test were done), a 5 to 8 slide exec deck, and a one-page model card.
- **Dates:** submit everything Dec 4. Demo Day Dec 5. No class Nov 28 (Thanksgiving).
- **Scoring (40 pts):** Business framing 10, Technical execution 10, Live demo 5, Responsible deployment 5, Presentation 10.
- **Demo Day format:** 5 minutes with a hard stop (30 second warning), then 2 minutes of judge Q&A. Segments are Problem and user 0:30, Approach 0:30, Live demo 2:00 (one real input, then one input that shows a limitation), Results and risks 1:00, Impact and ask 0:30. Bring a recorded backup of 60 seconds or less.
- **Judge questions to prepare for:** "Who uses this on Monday morning, and what do they stop doing?" "How do you know it works, and compared to what?" "Can you run it on this one?" "What does it get wrong, and who catches it?" "What should I decide, and what would it cost to scale?"
- **What loses points:** accuracy on imbalanced data, testing on training data, one cherry-picked example, no comparison to anything, generic bias statements with no test behind them, a tour of the code.

## Product

ClosetCast tells a traveler what to pack using the clothes they already own.

1. The user photographs their travel clothes once, one item per photo.
2. A vision AI (Claude or Gemini, chosen after testing both) labels each item. The user confirms or fixes the labels. This is the main guardrail.
3. The user enters the city and dates. The app pulls the forecast.
4. The app returns a packing list from the user's own closet, plus a missing-item alert.

- **User:** Maya, a consultant who flies to client sites twice a month. The night before a trip she checks a weather app and guesses. She overpacks, or underpacks and buys clothes on the trip.
- **Who pays:** a clothing retailer, because a "you're missing a rain jacket" alert reaches a shopper who needs one specific item now. Maya uses it free.
- **Cost of today's way:** published figures (bag fees, average spend on forgotten items) times trips per year times how often it happens, with the arithmetic shown. Vy is finding the figures.
- **Why now:** AI can label a clothing photo in seconds for a small cost.
- **Why AI:** a rule can't read a photo, and users won't type labels for 20 items. For packing, AI may not be needed. If rules match the LLM, use rules and say so.
- **Track:** C (interactive AI app), with chained steps like Track B.
- **Tools:** Streamlit (Python), Claude or Gemini vision API, Open-Meteo for weather, Colab for evaluation, Google Sheets for results.

## Build: four functions

Written and tested in Colab, then copied into the Streamlit app.

**1. Tagging** (photo in, JSON out)
- Fields: category, description, warmth (light/medium/heavy), waterproof (yes/no/unsure), formality (casual/business/formal), confidence (low/medium/high), evidence.
- Prompt: wardrobe analyst role, use only what's visible, JSON only with fixed values, 3 to 5 examples, "If unsure, say unsure. Never guess."
- Every answer is checked for valid JSON, all fields filled, and allowed values only. If a check fails, the user tags that item by hand.
- Record cost and time per photo, and cost for a 20-item wardrobe. Store the API key in Colab Secrets, not the notebook.

**2. Weather** (city and dates in)
- Once per trip: city, latitude, longitude, source ("forecast" or "typical").
- One row per day: date, high_f, low_f, rain_in.
- Request 16 forecast days (Open-Meteo's default is 7). If the trip ends more than 16 days out, use typical weather for those dates from the Historical Weather API and set source to "typical."
- Open-Meteo past forecasts have no rain-chance data, so the app uses rain amount and can show "0.3 in of rain expected Tuesday."

**3. Packing rules** (labels and forecast in, list and missing-item alert out)
- Proposed thresholds: pack something waterproof if any day's rain_in is 0.1 or more. Pack something heavy if any day's low_f is below 40°F. Five or six if-then lines in total.

**4. Packing LLM**
- The same job done by the AI, for comparison against the rules.

## Data

- **Photos:** about 150 phone photos of the team's own clothes (30 to 40 each), with varied backgrounds (black, white, bed, hanger). Weighted toward outerwear (rain jackets, softshells, windbreakers, puffers, wool coats, fleece, blazers), plus tops, bottoms, and shoes. If short on waterproof or heavy items, add 20 to 30 outdoor-brand product images as a separate group.
- **Answer key:** two teammates label every photo separately (category, warmth, waterproof, formality, checking care tags), plus clothing type (menswear/womenswear, outerwear/other). Track how often they agree. Lock by about Nov 16.
- **Photo split:** Person 5's 30 photos all go to test and nobody opens them until the end. Persons 1 to 4's 120 photos are shuffled into 50 dev and 70 test, for 100 test photos total. Both groups need waterproof and heavy items. The first 10-photo trial counts as dev. A "set" column in the answer-key sheet marks dev or test.
- **Test trips:** 30 real past trips (city and date range) from 2024 onward, 10 for dev and 20 locked. The forecast comes from the Open-Meteo Previous Runs API (previous_day3, hourly, converted to daily rows with rain_in as the sum, high_f as the max, and low_f as the min, in °F and inches). Actual weather comes from the Historical Weather API.

## Evaluation

**Tagging**
- Proposed targets: at least 85% recall on warmth and waterproof, and at least 90% precision on waterproof = yes. A false "waterproof" gets Maya wet. A missed one may tell her to buy a jacket she owns.
- Never report accuracy alone. Baselines are always guessing the most common label, and a smaller, cheaper model.
- Report counts ("11 of 13") with bootstrap confidence intervals. Report all 100 test photos and Person 5's photos alone.
- Break results down by menswear/womenswear and outerwear/other. This is the bias check.
- Run a small and a large model, and pick the cheapest that clears the targets.
- Tune the prompt on dev photos only, then lock it and run once on test.

**Packing**
- Run the 20 locked trips through the rules, the LLM, and a generic temperature-only checklist.
- Critical miss: the real weather had 0.1 inches of rain or more on a day, or a low below 40°F, and the app neither packed a matching item nor showed the alert.
- Target: fewer critical misses than both baselines.
- Every method gets the same human-confirmed labels and the forecast from before the trip. All are scored against the real weather.
- If the LLM and rules are within one or two trips, call it a tie and use rules.

**Speed**
- 3 to 5 people outside the team add 10 items by photo and by typing. Target at least twice as fast. Plant one wrong tag to see whether people confirm without reading.

**Optional training step: learn the rain threshold**
- Logistic regression predicting "did it actually rain 0.1 inches or more" from the 3-day-ahead forecast (rain amount, rainy hours, temperature).
- Thousands of days from several cities from 2024 onward, no labeling needed. Split by date with the most recent months locked as test.
- Choose the probability threshold on validation days, favoring recall. Compare to the 0.1-inch rule on test days with precision and recall for both.

## Risks and guardrails

- **AI calls a softshell waterproof.** Check precision on waterproof = yes. The user confirms every tag, and uncertain tags are highlighted and shown first.
- **Worse labels for some clothing types.** Check scores by group, and name the weakest group on the model card.
- **Wrong forecast, or trip too far out.** Show days until the trip and switch to typical weather.
- **Over-alerting because a retailer profits.** Alert only when nothing in the closet works.
- **User confirms without reading.** Test with the planted wrong tag.
- **Privacy:** photos go to Anthropic or Google, so check their data-retention terms. The app keeps labels, not photos. Nothing is bought or booked automatically.

## Demo plan

Pre-tagged wardrobe, then tag one item live, then judges pick a city, then the list appears, then a softshell failure is caught by the confirm step. Follow with our numbers next to the baselines, two real failures, and the guardrail. Close with value per traveler, cost to scale, and the ask.

## Timeline

- **Now:** tagging function plus a 10-photo test (rain jacket, softshell, heavy coat included). Find cost figures. Agree on the weather format and thresholds. Build the weather function, packing rules, packing LLM, Streamlit app, and tag-confirmation step. Everyone photographs 30 to 40 items.
- **By about Nov 16:** lock the answer keys, split the photos, write the 30 trips and pull their forecasts, prepare the generic checklist baseline, write down targets and the critical-miss definition, and lock the test set.
- **By Nov 21 (Week 6 dry run):** prompt tuned on dev only, tagging evaluation with subgroup breakdown, cost and speed recorded, packing evaluation, optional rain model, remaining guardrails in the app, app hosted online, failure examples picked, limitation input chosen, deck drafted.
- **By about Nov 29:** test on photos from people outside the team, run the timing test, add the dollar number to the deck, write the model card, record the backup demo, and do a final rehearsal.
- **Dec 4:** submit the deck, model card, and app link. **Dec 5:** Demo Day.

## Open decisions and known gaps (as of Nov 12)

- **Training step:** recommended yes, using the rain-threshold model, since the hand-in asks how the 5 phases of training, validation, and test were done. Use the class's exact phase names in the deck.
- **Cheaper-model baseline for tagging:** candidate is Marqo-FashionSigLIP, an open-source (Apache 2.0) fashion-tuned SigLIP model of about 203M parameters. It does zero-shot classification and runs locally in Colab, so its photos never leave the machine. It handles clothing, shoes, and accessories.
- **Add an overpacking metric** alongside critical misses, such as unneeded rain or heavy items per trip, or a luggage cap. Otherwise "pack everything" or "always alert" scores zero misses.
- **Rules use the same cutoffs as the critical-miss definition** (0.1 in, 40°F). Give the LLM the same thresholds in its prompt, or frame the comparison as how each method handles uncertain forecasts.
- **Warmth needs an "n/a" value** for items like sunglasses and belts, or limit the photo set to clothing and shoes. Beanies, hats, gloves, and scarves stay in warmth tagging.
- **Accessories in packing:** sunglasses can trigger off Open-Meteo's daily UV index. A beanie can trigger off the low or feels-like temperature.
- **Shoes:** photograph from the side, report shoes as their own subgroup, and give shoes their own packing slot. Waterproof shoes (Gore-Tex vs. mesh) are hard to tell apart in photos.
- **Owners:** name one for each area (product and business case, data and model, demo and build, evaluation and risk). Zane proposed taking build and demo.
- **The ask:** make it concrete, for example funding a pilot with one outdoor retailer to measure gap-alert clicks, plus the cost per 20-item wardrobe.
- **To confirm as a team:** targets (85% recall, 90% waterproof precision), thresholds (0.1 in, 40°F), and Claude vs. Gemini after testing both.

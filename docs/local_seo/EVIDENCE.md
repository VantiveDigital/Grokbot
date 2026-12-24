# Evidence register and research memo

Checked 14 and 15 December 2026. Public pages only. Adds to [local-search-backlog.md](../local-search-backlog.md).
Levels: **P** platform guidance, **C** our client data, **E** independent experiment or study, **V** vendor claim or anecdote.

## The short version

1. Getting the basics right (real categories, real services, honest reviews, working enquiry routes) is well supported.
2. No published test we found shows that **directions requests** raise rankings. Do not build on it, and never fake them.
3. Two studies suggest **hiding the address** goes with weaker map results. Google still requires it for businesses that
   do not see customers there. It explains a limit; it is not a lever.
4. Weekly posts did not move rankings in the one test we could read. Keep them for trust and clicks.
5. Everything independent here is North American or of unstated market. None of it is a UK mobile trade.

## Register

| # | Claim | Level | Source | Market, sample, control | Limits | Local test |
|---|---|---|---|---|---|---|
| 1 | Local results rest on relevance, distance and prominence. Review count and rating help prominence. Rank cannot be bought | P | [Google 7091](https://support.google.com/business/answer/7091?hl=en-GB) | Global | No weights published | None needed |
| 2 | Service-area businesses list up to 20 areas, not a radius, and hide the address if customers are not served there | P | [Google 9157481](https://support.google.com/business/answer/9157481?hl=en-GB) | Global | Eligibility, not ranking | None needed |
| 3 | Direction, call and click metrics cover verified profiles only. Search terms update monthly. Directions are adjusted for repeat taps and cancellations | P | [Google 9918094](https://support.google.com/business/answer/9918094?hl=en-GB) | Global | Definitions change, so long comparisons can mislead | Note definition changes as confounders |
| 4 | Use the real business name, no added keywords. Choose as few and as specific categories as possible | P | [Google 3038177](https://support.google.com/business/answer/3038177?hl=en-GB) | Global | | None needed |
| 5 | No incentives, no selective asking, no requests for particular review content, no fake engagement | P | [Google 7400114](https://support.google.com/contributionpolicy/answer/7400114?hl=en-GB) | Global | | None needed |
| 6 | Doorway pages, scaled low-value pages and stuffed town lists breach search policy | P | [Google spam policies](https://developers.google.com/search/docs/essentials/spam-policies) | Global | | None needed |
| 7 | Search Console: newest data can be preliminary; chart and table totals can differ | P | [Google 7576553](https://support.google.com/webmasters/answer/7576553?hl=en) | Global | The page says nothing on hidden rare queries, row limits, time zone or profile links. Do not rely on it for those | Compare the query total with the site total |
| 8 | Hiding the address was followed by lower rankings and calls, which came back when it was restored | E | [Sterling Sky](https://www.sterlingsky.ca/hiding-address-google-business-ranking/) | Market not stated. Two or three listings from one home service client. Before, after and reversed. No control | Tiny sample, one client | **Do not test on clients.** Google's rule comes first |
| 9 | Service-area businesses tend to rank lower for "near me" | E | [Sterling Sky, Nov 2025](https://www.sterlingsky.ca/what-gets-you-ranking-for-near-me-2025/) | US and Canada. 8,186 businesses, 200 cities, five home trades. Correlation only | No cause shown. Mobile trades may differ in age, reviews and location | Compare our hidden and visible address clients once there are 10 or more |
| 10 | Nine weeks of weekly posts had no measurable effect on the map pack | E | [Sterling Sky, 2021](https://www.sterlingsky.ca/do-google-posts-impact-ranking/) | Three idle listings, 441 keywords. No untreated group; one listing was filtered | Old and small. Two of three were marketing firms | Not worth scan money |
| 11 | Directions requests boost rankings | V | [Whitespark newsletter, Feb 2026](https://whitespark.beehiiv.com/p/how-to-increase-driving-directions-to-your-business) | No study. Cites a second-hand story of 100 phones | No data, and the method is fake engagement | See below |
| 12 | Services on the profile affect ranking | V | Third-party reports only | Primary test not found | Second-hand | Add a real missing service to one profile, change nothing else |
| 13 | Organic `local_pack` items carry a `cid`, not a `place_id`. Maps items carry both | P | [Organic](https://docs.dataforseo.com/v3/serp/google/organic/live/advanced/), [Maps](https://docs.dataforseo.com/v3/serp/google/maps/live/advanced/) | Provider docs | Docs, not a live response (no spend was allowed) | Read the first paid response before trusting matches |
| 14 | Search volume takes a location name such as "London,England,United Kingdom" | P | [DataForSEO](https://docs.dataforseo.com/v3/keywords_data/google_ads/search_volume/live/) | Provider docs | Support for smaller towns not confirmed | Check the provider's location list first |

**Contrary evidence.** On 8 and 9, forum practitioners dispute any ranking effect from hiding an address, and Google does
not list it as a factor. On 10, some practitioners still value posts for visibility. On review counts, a higher total
often fails to win: the search summary of one 1,000-result analysis said 71 of 100 searches had a lower-placed business
with more reviews (summary only, page not opened).

**What may carry over to a UK trade.** Distance, category fit and honest reviews come from Google's own guidance, so they
should. The size of any effect from items 8 to 12 should not be assumed: those areas are larger, denser or different trades.

## Nik's directions idea

The idea mixes three separate things:

| Thing | What we know |
|---|---|
| Real people asking for directions | Mostly follows visibility and having premises to visit. It is a result at least as much as a cause |
| Whether a directions button shows | Depends on the profile having a public address. A mobile trade with a hidden address usually has none |
| Where the business shows on the map | Google names relevance, distance and prominence. It does not name directions |

**Verdict: defer, and reject any attempt to create directions.** The only positive evidence is an anecdote about faking them.
Any link would also be confused by distance and by having real premises. Showing a home address or inventing a shopfront
to get the button is ruled out.

Cheapest test that would change this: use the free daily directions data for clients with genuine premises, and see whether
a rise in directions comes *before* a rise in map views, after allowing for seasonality. It needs no scans. It would still
only show timing, not cause. Groundwork's trials already leave directions out for hidden-address clients, which is right.

## Decision per idea

| Idea | Decision | Why |
|---|---|---|
| Accurate categories, services, hours and name | **Adopt** | Google guidance |
| Honest review requests to every customer, by text and NFC card | **Adopt** | Google guidance, existing flow |
| Fixing broken enquiry routes before ranking work | **Adopt** | Cannot win work through a broken line |
| Separate pack and Maps readings, matched on cid | **Adopt** | Provider docs, and needed for a fair comparison |
| One review milestone from the usual third-place rival | **Test** | Sensible, unproven. Judge on reviews gained, not rank |
| Adding a genuine missing service | **Test** | Plausible, second-hand evidence |
| Better service page for a main job | **Test** | Relevance is in the guidance; size unknown |
| The scoring weights against a plain "trade + town" choice | **Test** | The engine records both. No evidence yet that scoring wins |
| Posts as a ranking tool | **Reject** for ranking, keep for trust | One small test, no effect |
| More specific main category | **Defer** | Large possible harm. Only when the current one is plainly wrong, with Nik's approval |
| Directions as a ranking tool | **Defer**; faking **rejected** | Anecdote only; policy breach |
| Changing address display for rank | **Reject** | Google's eligibility rule |
| Service counts such as "about 32" | **Reject** | No source. Encourages services the client does not do |
| Town-swap pages, keywords in the name, review gating or rewards | **Reject** | Policy breaches |
| Geo-tagging photos | **Reject** | No evidence found |

## Paige by Merchynt

From the [public page](https://www.merchynt.com/paige), read 14 December 2026. Price shown: $99 a month per profile.
It states no guarantee. Its results are its own case studies, and one figure is labelled illustrative. How it chooses or
scores anything is **unknown**; nothing here guesses at it. Cost is build effort for us, in my estimate.

| Capability | Status | What we have | Gap | Cost to close |
|---|---|---|---|---|
| Profile description, services and attributes | Confirmed (claimed) | `gbp_audit.py`, `gbp_services.py`, onboarding by hand | Proposals per service with evidence | Small. The engine now gives the reason |
| Scheduled posts | Confirmed (claimed) | 12 recurring GHL posts per client | None | None |
| Photos | Confirmed (claimed) | Client photo drip in GHL | None worth adding | None |
| Review replies and requests | Confirmed (claimed) | GHL Reviews AI, text flow, NFC card | None | None |
| Map heatmaps | Confirmed (claimed) | `map_grid.py`, Groundwork scans | Fair comparisons over time | Built here, offline |
| Up to 10 tracked keywords | Confirmed (claimed) | Groundwork keywords | A reason for each choice | Built here, offline |
| Monthly reports | Confirmed (claimed) | `monthly_report.py`, Groundwork | Comparable numbers in the report | Small, after release |
| Competitor analysis | Confirmed (claimed) | Groundwork benchmark | Whole-pack sample | Built here, needs new scans |
| AI visibility | Confirmed (claimed), method unknown | Nothing | Unclear value for trades | Defer |
| Automatic keyword choice by area | Inferred | Engine's term plan | | |
| Testing which change helped | Unknown | Engine's experiment record | | |

Conclusion: no reason to buy it. The gap worth closing was fair measurement and a reason for each step.

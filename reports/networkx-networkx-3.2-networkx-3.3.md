# Suspects for `nx.has_path` in https://github.com/networkx/networkx

Range `networkx-3.2` → `networkx-3.3`: **208 commits** from the PERFHOUND gateway (136 with changed functions, 0 with a pull request).

| Ranker | Rank of the expected culprit |
|---|---|
| BM25 | 91 of 208 |
| Hybrid retrieval | 100 of 208 |

## BM25: top 10

| # | Commit | Message | Changed functions |
|---|---|---|---|
| 1 | `948fdcdf` | Minor touchups to the beamsearch module (#7059) * MAINT: Rm… | <module>, bfs_beam_edges, <module>, test_narrow |
| 2 | `16480b10` | fix: Include singleton/trivial paths in all_simple_paths & … | all_simple_edge_paths, all_simple_paths, test_all… |
| 3 | `5d2f19b8` | Undeprecate ``nx_pydot`` now that pydot is actively maintai… | set_warnings, <module>, from_pydot, graphviz_layo… |
| 4 | `5872457b` | Fix minimum_spanning_arborescence regression (#7280) * Fix … | <module>, find_optimum, maximum_spanning_arboresc… |
| 5 | `e35e98b7` | DOC: build with nx-parallel extra documentation information… | — |
| 6 | `d06bbe06` | Added feature modular graph product (#7227) * Implementatio… | <module>, modular_product, test_modular_product, … |
| 7 | `de85e3fe` | renaming backend `func_info` dictionary's keys (#7219) * re… | <module>, _make_doc |
| 8 | `5c9e8c35` | Update pygraphviz (#7216) | — |
| 9 | `e517554b` | Fix #7339. `shortest_path` inconsisitent with warning (#734… | global_reaching_centrality, shortest_path, test_a… |
| 10 | `dd6d68e2` | Changed return types of shortest path methods to improve co… | global_reaching_centrality, shortest_path, test_a… |

## Hybrid retrieval: top 10

| # | Commit | Message | Changed functions |
|---|---|---|---|
| 1 | `16480b10` | fix: Include singleton/trivial paths in all_simple_paths & … | all_simple_edge_paths, all_simple_paths, test_all… |
| 2 | `dd6d68e2` | Changed return types of shortest path methods to improve co… | global_reaching_centrality, shortest_path, test_a… |
| 3 | `e005b692` | Undo change in return type of `single_target_shortest_path_… | test_single_target_shortest_path_length, single_t… |
| 4 | `e517554b` | Fix #7339. `shortest_path` inconsisitent with warning (#734… | global_reaching_centrality, shortest_path, test_a… |
| 5 | `5d2f19b8` | Undeprecate ``nx_pydot`` now that pydot is actively maintai… | set_warnings, <module>, from_pydot, graphviz_layo… |
| 6 | `948fdcdf` | Minor touchups to the beamsearch module (#7059) * MAINT: Rm… | <module>, bfs_beam_edges, <module>, test_narrow |
| 7 | `72d1f680` | ENH: Speed up common/non_neighbors by using _adj dict opera… | cn_soundarajan_hopcroft, predict, common_neighbor… |
| 8 | `d68caf64` | Ensure warnings related to changes in shortest_path returns… | shortest_path, single_target_shortest_path_length… |
| 9 | `d3e06a1e` | [A-star] Added expansion pruning via cutoff if cutoff is pr… | astar_path, astar_path_length, test_astar_admissi… |
| 10 | `f193b00f` | DOC: Add example to generic_bfs_edges to demonstrate the `n… | — |

Next: measure the suspects in this order with `perfhound localize` (PERFHOUND repo), or replay recorded runs through step3's SPRT search.

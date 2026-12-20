from app.coverage import CorridorNetwork


def test_golden_hour_coverage_identifies_gaps_and_improves():
    net = CorridorNetwork()
    res = net.analyze_golden_hour_coverage(recommend_k=2)
    assert res["total_sampled_points"] > 20
    assert res["baseline_covered_pct"] < 100.0
    assert res["optimized_covered_pct"] > res["baseline_covered_pct"]
    assert len(res["recommended_prepositioning"]) == 2

"""Golden-Hour Coverage Map and road-network routing over curated corridor data (Section 3.4)."""

import heapq
import json
import math
from typing import Dict, List, Optional, Tuple
from app.config import DATA_DIR, GOLDEN_HOUR_MINUTES


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class CorridorNetwork:
    def __init__(self, corridor_path=None):
        path = corridor_path or (DATA_DIR / "corridor.json")
        with open(path, "r", encoding="utf-8") as f:
            self.raw = json.load(f)

        self.nodes: Dict[str, Dict] = {n["id"]: n for n in self.raw["nodes"]}
        self.edges: List[Dict] = self.raw["edges"]
        self.hospitals: List[Dict] = self.raw["hospitals"]
        self.baseline_ambulances: List[Dict] = self.raw["baseline_ambulances"]
        self.assumptions: Dict = self.raw["assumptions"]

        self.adj: Dict[str, List[Tuple[str, float, float]]] = {nid: [] for nid in self.nodes}
        for e in self.edges:
            travel_min = (e["distance_km"] / e["speed_kmph"]) * 60.0
            self.adj[e["from"]].append((e["to"], travel_min, e["distance_km"]))
            self.adj[e["to"]].append((e["from"], travel_min, e["distance_km"]))

    def nearest_node(self, lat: float, lon: float) -> Tuple[str, float]:
        best_id = None
        best_dist = float("inf")
        for nid, n in self.nodes.items():
            d = haversine_meters(lat, lon, n["lat"], n["lon"])
            if d < best_dist:
                best_dist = d
                best_id = nid
        return best_id, best_dist

    def shortest_travel_minutes(self, src_node: str, dst_node: str) -> Tuple[float, float]:
        """Return (travel_minutes, distance_km) along the road graph via Dijkstra."""
        if src_node == dst_node:
            return 0.0, 0.0
        pq: List[Tuple[float, float, str]] = [(0.0, 0.0, src_node)]
        best: Dict[str, float] = {src_node: 0.0}
        while pq:
            t_min, d_km, u = heapq.heappop(pq)
            if u == dst_node:
                return round(t_min, 1), round(d_km, 1)
            if t_min > best.get(u, float("inf")):
                continue
            for v, w_min, w_km in self.adj[u]:
                nt = t_min + w_min
                if nt < best.get(v, float("inf")):
                    best[v] = nt
                    heapq.heappush(pq, (nt, d_km + w_km, v))
        return float("inf"), float("inf")

    def sample_corridor_points(self, step_km: float = 5.0) -> List[Dict]:
        """Sample points roughly every step_km along every corridor edge."""
        samples: List[Dict] = []
        seen_nodes = set()
        for idx, e in enumerate(self.edges):
            u = self.nodes[e["from"]]
            v = self.nodes[e["to"]]
            dist = e["distance_km"]
            edge_min = (dist / e["speed_kmph"]) * 60.0
            n_steps = max(1, int(round(dist / step_km)))
            for s in range(n_steps + 1):
                frac = s / n_steps
                if frac == 0.0 and u["id"] in seen_nodes:
                    continue
                if frac == 1.0 and v["id"] in seen_nodes:
                    continue
                if frac == 0.0:
                    seen_nodes.add(u["id"])
                if frac == 1.0:
                    seen_nodes.add(v["id"])

                samples.append({
                    "sample_id": f"SEG-{idx:02d}-{s:02d}",
                    "edge_from": u["id"],
                    "edge_to": v["id"],
                    "frac": frac,
                    "road_type": e["road_type"],
                    "x": round(u["x"] + frac * (v["x"] - u["x"]), 1),
                    "y": round(u["y"] + frac * (v["y"] - u["y"]), 1),
                    "lat": round(u["lat"] + frac * (v["lat"] - u["lat"]), 5),
                    "lon": round(u["lon"] + frac * (v["lon"] - u["lon"]), 5),
                    "time_to_from_min": round(frac * edge_min, 1),
                    "time_to_to_min": round((1.0 - frac) * edge_min, 1),
                    "label": (
                        u["name"] if frac == 0.0 else v["name"] if frac == 1.0
                        else f"{u['name']}–{v['name']} ({int(round(frac * dist))} km)"
                    ),
                })
        return samples

    def _point_to_node_minutes(self, pt: Dict, target_node: str) -> float:
        t_u, _ = self.shortest_travel_minutes(pt["edge_from"], target_node)
        t_v, _ = self.shortest_travel_minutes(pt["edge_to"], target_node)
        return round(min(pt["time_to_from_min"] + t_u, pt["time_to_to_min"] + t_v), 1)

    def analyze_golden_hour_coverage(
        self,
        extra_ambulance_nodes: Optional[List[str]] = None,
        recommend_k: int = 2,
        threshold_min: int = GOLDEN_HOUR_MINUTES,
    ) -> Dict:
        """Evaluate baseline coverage and recommend optimal pre-positioning sites."""
        samples = self.sample_corridor_points(step_km=5.0)
        capable_hospitals = [h for h in self.hospitals if h["trauma_level"] in ("Level I", "Level II")]

        mob_min = self.assumptions["dispatch_mobilization_min"]
        stab_min = self.assumptions["scene_stabilization_min"]
        base_amb_nodes = [a["node_id"] for a in self.baseline_ambulances]
        active_amb_nodes = base_amb_nodes + (extra_ambulance_nodes or [])

        def evaluate_points(amb_nodes: List[str]) -> List[Dict]:
            out = []
            for pt in samples:
                amb_min = min(self._point_to_node_minutes(pt, an) for an in amb_nodes)
                best_hosp = None
                hosp_min = float("inf")
                for h in capable_hospitals:
                    tm = self._point_to_node_minutes(pt, h["node_id"])
                    if tm < hosp_min:
                        hosp_min = tm
                        best_hosp = h
                total_min = round(mob_min + amb_min + stab_min + hosp_min, 1)
                out.append({
                    **pt,
                    "ambulance_travel_min": round(amb_min, 1),
                    "hospital_travel_min": round(hosp_min, 1),
                    "nearest_capable_hospital": best_hosp["name"] if best_hosp else None,
                    "total_golden_hour_min": total_min,
                    "within_golden_hour": total_min <= threshold_min,
                })
            return out

        baseline_eval = evaluate_points(base_amb_nodes)
        baseline_within = sum(1 for p in baseline_eval if p["within_golden_hour"])

        # Greedy optimization to pick recommend_k pre-positioning nodes
        chosen_recs: List[Dict] = []
        current_nodes = list(base_amb_nodes)
        candidate_nodes = [nid for nid in self.nodes if nid not in current_nodes]

        for _ in range(recommend_k):
            best_nid = None
            best_score = (-1, float("inf"))
            best_eval = None
            for nid in candidate_nodes:
                if nid in current_nodes:
                    continue
                ev = evaluate_points(current_nodes + [nid])
                within = sum(1 for p in ev if p["within_golden_hour"])
                avg_min = sum(p["total_golden_hour_min"] for p in ev) / len(ev)
                score = (within, -avg_min)
                if score > best_score:
                    best_score = score
                    best_nid = nid
                    best_eval = ev
            if best_nid:
                current_nodes.append(best_nid)
                within_cnt = sum(1 for p in best_eval if p["within_golden_hour"])
                avg_m = round(sum(p["total_golden_hour_min"] for p in best_eval) / len(best_eval), 1)
                chosen_recs.append({
                    "node_id": best_nid,
                    "node_name": self.nodes[best_nid]["name"],
                    "road": self.nodes[best_nid]["road"],
                    "x": self.nodes[best_nid]["x"],
                    "y": self.nodes[best_nid]["y"],
                    "cumulative_covered_pct": round(100.0 * within_cnt / len(samples), 1),
                    "cumulative_avg_total_min": avg_m,
                })

        active_eval = evaluate_points(active_amb_nodes)
        active_within = sum(1 for p in active_eval if p["within_golden_hour"])
        optimized_eval = evaluate_points(current_nodes)
        opt_within = sum(1 for p in optimized_eval if p["within_golden_hour"])

        return {
            "corridor_name": self.raw["corridor_name"],
            "threshold_minutes": threshold_min,
            "assumptions": self.assumptions,
            "total_sampled_points": len(samples),
            "baseline_ambulance_nodes": base_amb_nodes,
            "baseline_covered_count": baseline_within,
            "baseline_covered_pct": round(100.0 * baseline_within / len(samples), 1),
            "baseline_avg_total_min": round(sum(p["total_golden_hour_min"] for p in baseline_eval) / len(samples), 1),
            "baseline_max_total_min": max(p["total_golden_hour_min"] for p in baseline_eval),
            "active_ambulance_nodes": active_amb_nodes,
            "active_covered_pct": round(100.0 * active_within / len(samples), 1),
            "recommended_prepositioning": chosen_recs,
            "optimized_covered_pct": round(100.0 * opt_within / len(samples), 1),
            "optimized_avg_total_min": round(sum(p["total_golden_hour_min"] for p in optimized_eval) / len(samples), 1),
            "points": active_eval,
            "nodes": list(self.nodes.values()),
            "edges": self.edges,
            "hospitals": self.hospitals,
        }

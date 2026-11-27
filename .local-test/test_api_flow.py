"""End-to-end API flow: puncture evidence -> stitch plan -> fragile yarn check."""
import sys
import tempfile

sys.path.insert(0, "/workspace")

from selvedge.web import create_app


def call(client, method, path, payload=None):
    fn = getattr(client, method)
    response = fn(path, json=payload) if payload is not None else fn(path)
    data = response.get_json()
    assert response.status_code < 400, f"{method} {path} -> {response.status_code} {data}"
    return data


def main():
    tmp = tempfile.mkdtemp()
    app = create_app(tmp)
    client = app.test_client()

    survey = call(client, "post", "/api/workspaces/demo", {})
    ws_id = survey["id"]
    overview = call(client, "get", f"/api/workspaces/{ws_id}")
    capture = overview["captures"][0]
    cap_id = capture["id"]
    print("demo survey:", ws_id, "capture:", capture["measurement"]["name"])

    # 1. Needle puncture evidence on the seam region and save it.
    puncture_params = {
        "operation": "punctures", "captures": [cap_id], "save": True,
        "params": {"points": [[210, 80], [260, 80], [260, 260], [210, 260]]},
    }
    puncture_result = call(client, "post", f"/api/workspaces/{ws_id}/measure", puncture_params)
    puncture_id = puncture_result["id"]
    marks = puncture_result["report"]["punctures"]
    print("saved puncture finding:", puncture_id, "marks:", len(marks))
    assert marks, "demo seam should contain needle marks"

    # Split the detected marks into a left and a right row by x coordinate.
    xs = sorted({m["position"][0] for m in marks})
    split = (xs[0] + xs[-1]) / 2
    left = sorted((m["position"] for m in marks if m["position"][0] <= split),
                  key=lambda p: p[1])[:4]
    right = sorted((m["position"] for m in marks if m["position"][0] > split),
                   key=lambda p: p[1])[:6]
    print("left row:", left)
    print("right row:", right)
    assert len(left) >= 1 and len(right) >= len(left)

    previous = [{"position": m["position"]} for m in marks]

    # 2. Stitch plan referencing the existing puncture evidence; save it on the same photo.
    plan_body = {
        "operation": "stitch-plan", "captures": [cap_id], "save": True,
        "params": {
            "left_holes": left, "right_holes": right,
            "maximum_span_mm": 12.0, "preference": "reuse",
            "previous_punctures": previous,
        },
    }
    plan_result = call(client, "post", f"/api/workspaces/{ws_id}/measure", plan_body)
    plan_id = plan_result["id"]
    stats = plan_result["report"]["statistics"]
    print("plan stats:", stats)
    assert stats["plan_found"] is True
    assert plan_result["report"]["captures"][0]["id"] == cap_id
    # Ordering and one-use invariants.
    rights = [row["right_hole"] for row in plan_result["report"]["stitches"]]
    assert rights == sorted(rights) and len(set(rights)) == len(rights)
    assert all(row["span_mm"] <= 12.0 for row in plan_result["report"]["stitches"])

    # 3. Fragile yarn check selects the stored plan via plan_result_id (no explicit stitches).
    yarn_body = {
        "operation": "fragile-yarn", "captures": [cap_id], "save": True,
        "params": {
            "points": [[180, 60], [290, 60], [290, 280], [180, 280]],
            "plan_result_id": plan_id, "maximum_stitches_per_yarn": 1,
        },
    }
    yarn_result = call(client, "post", f"/api/workspaces/{ws_id}/measure", yarn_body)
    yarn_report = yarn_result["report"]
    assert len(yarn_report["stitches"]) == len(plan_result["report"]["stitches"])
    print("fragile-yarn via plan; ribs:", yarn_report["statistics"]["identified_ribs"],
          "over cap:", yarn_report["statistics"]["yarns_over_cap"],
          "usable:", yarn_report["decision"]["usable"])
    # Resolved params persist the concrete stitch lines, not the plan id.
    assert "plan_result_id" not in yarn_result["params"]
    assert yarn_result["params"]["stitches"] == [
        [row["start"], row["end"]] for row in plan_result["report"]["stitches"]
    ]

    # 4. A plan from another survey / wrong operation is rejected.
    other = call(client, "post", "/api/workspaces", {"title": "second", "location": ""})
    bad = {
        "operation": "fragile-yarn", "captures": [cap_id],
        "params": {"plan_result_id": plan_id, "points": yarn_body["params"]["points"]},
    }
    response = client.post(f"/api/workspaces/{other['id']}/measure", json=bad)
    assert response.status_code == 400, response.get_json()
    print("OK cross-survey plan rejected:", response.get_json()["error"])
    bad["params"]["plan_result_id"] = puncture_id
    response = client.post(f"/api/workspaces/{ws_id}/measure", json=bad)
    assert response.status_code == 400
    print("OK non-plan result rejected:", response.get_json()["error"])

    # 5. Reproduction of both saved findings matches the stored planes.
    for result_id in (plan_id, yarn_result["id"]):
        replay = call(client, "post", f"/api/results/{result_id}/reproduce", {})
        assert replay["match"] is True, replay
        print("OK reproduce", result_id)

    # 6. Review gating: an infeasible plan cannot be verified.
    infeasible = call(client, "post", f"/api/workspaces/{ws_id}/measure", {
        "operation": "stitch-plan", "captures": [cap_id], "save": True,
        "params": {"left_holes": left, "right_holes": right, "maximum_span_mm": 0.05},
    })
    assert infeasible["report"]["decision"]["usable"] is False
    review = client.post(f"/api/results/{infeasible['id']}/review",
                         json={"status": "verified", "revision": 0, "reviewer": "AB"})
    assert review.status_code == 400, review.get_json()
    print("OK unusable plan cannot be verified:", review.get_json()["error"])

    # 7. The usable plan can be verified and shows the yarn layer.
    layers = call(client, "get", f"/api/results/{yarn_result['id']}/layers")
    print("yarn result layers:", layers["layers"])
    assert "yarn" in layers["layers"]
    ok_review = call(client, "post", f"/api/results/{plan_id}/review",
                     {"status": "verified", "revision": 0, "reviewer": "AB"})
    assert ok_review["eligibility"]["eligible"] is True

    print("\nEND-TO-END API CHECKS PASSED")


if __name__ == "__main__":
    main()

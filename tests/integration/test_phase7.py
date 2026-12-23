from test_review import decide, evaluate, launch, workspace
from test_review import draft as draft


def test_published_workflow_invalidates_approval_and_pins_run_overlay(client, draft):
    scope, campaign, headers, version = draft
    journey = f"{campaign}/journey"
    original = client.get(journey, headers=headers).json()
    original_approval = decide(
        client, campaign, headers, evaluate(client, campaign, headers, version)
    ).json()
    graph, layout = original["graph"], original["layout"]
    wait = next(node for node in graph["nodes"] if node["key"] == "wait")
    wait["next"] = "approval"

    def publish(number):
        return client.post(
            journey,
            headers=headers,
            json={
                "expected_version": number,
                "graph": graph,
                "layout": layout,
            },
        )

    assert publish(0).status_code == 422
    wait["next"] = "email"
    wait["seconds"] = 10
    layout["wait"]["x"] = 83
    published = publish(0)
    assert published.status_code == 201, published.text
    assert published.json()["number"] == 1
    assert publish(0).status_code == 409
    assert launch(client, campaign, headers, original_approval["id"]).status_code == 409
    current_approval = decide(
        client, campaign, headers, evaluate(client, campaign, headers, version)
    ).json()
    started = launch(client, campaign, headers, current_approval["id"])
    assert started.status_code == 202, started.text
    run = f"{scope}/runs/{started.json()['run_id']}"
    assert publish(1).status_code == 409
    assert client.post(f"{run}/cancel", headers=headers).status_code == 200
    wait["seconds"] = 27
    assert publish(1).status_code == 201
    historical = client.get(run, headers=headers).json()
    assert historical["layout"]["wait"]["x"] == 83
    assert next(n for n in historical["graph"]["nodes"] if n["key"] == "wait")["seconds"] == 10


def test_hybrid_retrieval_matches_synonyms_and_excludes_revoked_or_foreign_claims(client, draft):
    scope, _, headers, _ = draft
    other, other_headers = workspace(client, "Another workspace")
    claims = client.get(f"{scope}/context/claims", headers=headers).json()["items"]
    claim = claims[0]

    def search(root, key, method="hybrid", q="sketch"):
        return client.post(
            f"{root}/retrieve", headers=key, json={"query": q, "method": method}
        ).json()

    assert search(scope, headers, "lexical") == []
    assert search(scope, headers, "vector")[0]["source_id"] == claim["id"]
    assert search(scope, headers)[0]["revision"] == claim["revision"]
    assert search(other, other_headers, q="diagramming") == []
    assert (
        client.patch(
            f"{scope}/context/claims/{claim['id']}",
            headers=headers,
            json={
                "product_id": claim["product_id"],
                "statement": claim["statement"],
                "source": claim["source"],
                "active": False,
            },
        ).status_code
        == 200
    )
    assert search(scope, headers, q="diagramming") == []

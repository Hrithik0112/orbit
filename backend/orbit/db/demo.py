from sqlalchemy.orm import Session

from orbit.db.models import Campaign, Claim, Contact, Persona, Product, Workspace

BRAND_RULES = "Use precise language. Avoid performance guarantees and claims about collaboration."
PERSONAS = {
    "Engineering managers": "Explain architecture decisions across engineering teams.",
    "Software architects": "Draft diagrams to explore and communicate system designs.",
}


def seed_demo(session: Session, workspace: Workspace) -> None:
    workspace.brand_rules = BRAND_RULES
    product = Product(
        workspace_id=workspace.id, name="Archflow", description="AI-assisted diagramming product."
    )
    session.add(product)
    session.flush()
    session.add(
        Claim(
            workspace_id=workspace.id,
            product_id=product.id,
            statement="Archflow is an AI-assisted diagramming product.",
            source="Orbit PRD: Golden-path demo",
            active=True,
        )
    )
    for segment, description in PERSONAS.items():
        session.add(Persona(workspace_id=workspace.id, name=segment, description=description))
    for number in range(1, 201):
        session.add(
            Contact(
                workspace_id=workspace.id,
                name=f"Demo contact {number:03d}",
                email=f"contact-{number:03d}@archflow.example",
                segment=tuple(PERSONAS)[(number - 1) % 2],
            )
        )
    session.add(
        Campaign(
            workspace_id=workspace.id,
            name="Archflow trial campaign",
            objective="Generate 20 qualified trial sign-ups in a fictional 30-day campaign.",
            budget_cents=10_000,
        )
    )

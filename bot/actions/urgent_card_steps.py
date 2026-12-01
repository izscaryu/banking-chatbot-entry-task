"""Hitni koraci za izgubljenu ili ukradenu karticu.

Analiza povijesti razgovora pokazala je da je LLM na prijavu neovlaštenih
transakcija savjetovao „Wait until tomorrow…”, iako dokument kaže da karticu
treba odmah blokirati. Zato se hitni koraci uvijek vraćaju iz fiksnog predloška
u routes.yaml, a RAG dokumenti i dalje se dohvaćaju i vidljivi su u Historyju.

Ako predložak nedostaje, akcija ne vraća override pa ruta normalno generira
RAG odgovor.
"""

from core.actions_sdk import ActionInput, ActionResult, run_action


def handle(action_input: ActionInput) -> ActionResult:
    message = action_input.config.get("message")

    if not isinstance(message, str) or not message.strip():
        return ActionResult(
            ok=False,
            variables={"template_used": False},
            error="Missing 'message' in action config; falling back to RAG answer.",
        )

    return ActionResult(
        ok=True,
        variables={"template_used": True},
        llm_context="The user received the fixed urgent card blocking steps.",
        assistant_message_override=message.strip(),
    )


if __name__ == "__main__":
    run_action(handle)

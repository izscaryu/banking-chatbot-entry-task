from core.actions_sdk import ActionInput, ActionResult, get_redis_client, run_action


def handle(action_input: ActionInput) -> ActionResult:
    redis_client = get_redis_client()

    counter_prefix = str(action_input.config.get("counter_prefix", "demo_counter"))

    if action_input.user.is_anonymous:
        counter_owner = f"anonymous:{action_input.conversation.conversation_id}"
        owner_label = "this anonymous conversation"
        owner_label_hr = "ovaj anonimni razgovor"
    else:
        user_key = action_input.user.user_id or action_input.user.username
        counter_owner = f"user:{user_key}"
        owner_label = f"user {user_key}"
        owner_label_hr = f"korisnika {user_key}"

    redis_key = f"{counter_prefix}:{counter_owner}"

    current_value = redis_client.incr(redis_key)

    return ActionResult(
        ok=True,
        variables={
            "redis_key": redis_key,
            "counter_value": current_value,
            "owner_label": owner_label,
        },
        llm_context=(
            f"This is a Redis proof of concept. "
            f"The key '{redis_key}' was incremented. "
            f"The current counter value for {owner_label} is {current_value}."
        ),
        assistant_message_override=(
            f"Ovo je jednostavna Redis demonstracija. Brojač za {owner_label_hr} "
            f"sada iznosi {current_value}."
        ),
    )


if __name__ == "__main__":
    run_action(handle)
"""Rule-based topic analytics; all values are calculated from stored attempts."""


def performance_label(percentage):
    if percentage < 60:
        return "Needs Practice"
    if percentage < 80:
        return "Improving"
    return "Strong"


def summarize_topics(topic_rows):
    """Convert aggregated DB rows into topic summaries with attempt trends."""
    summaries = []
    for row in topic_rows:
        scores = [item["percentage"] for item in row["attempts"]]
        latest = scores[-1] if scores else None
        previous = scores[-2] if len(scores) > 1 else None
        total_questions = sum(item.get("total_questions", 0) or 0 for item in row["attempts"])
        correct_answers = sum(item.get("correct_count", 0) or 0 for item in row["attempts"])
        category = performance_label(latest) if latest is not None else "Not attempted"
        summaries.append({
            "id": row["id"], "name": row["name"], "subject": row["subject"],
            "description": row["description"], "guidance": row["guidance"],
            "attempts": len(scores), "latest": latest, "previous": previous,
            "change": round(latest - previous, 1) if latest is not None and previous is not None else None,
            "category": category,
            "status": category if len(scores) >= 2 or latest is None or latest < 60 else "Limited data",
            "total_questions": total_questions, "correct_answers": correct_answers,
            "incorrect_answers": total_questions - correct_answers,
            "accuracy": round(correct_answers * 100 / total_questions, 1) if total_questions else None,
            "repeated_mistakes": row.get("repeated_mistakes", 0),
        })
    return summaries


def recommendation_for(topic):
    """Build a practical recommendation using topic guidance and score bands."""
    if topic["latest"] is None:
        return None
    if topic["latest"] < 60:
        lead = f"Your performance in {topic['name']} needs improvement."
        action = "Review the fundamentals, work through the practice steps below, then retake the quiz."
    elif topic["latest"] < 80:
        lead = f"You are making progress in {topic['name']}."
        action = "Review any missed questions and strengthen the concepts listed below before another attempt."
    else:
        lead = f"You are strong in {topic['name']}."
        action = "Keep your understanding fresh with occasional review and try a more challenging topic next."
    if topic["change"] is not None:
        trend = " Your latest score improved." if topic["change"] > 0 else " Your latest score declined." if topic["change"] < 0 else " Your score was unchanged."
    else:
        trend = ""
    if topic.get("attempts", 0) < 2 and topic["latest"] >= 80:
        lead = f"You scored well in {topic['name']}, but one attempt is not enough to confirm a strong result."
        action = "Try another practice quiz so BrightPath can show whether this result is consistent."
    return {"topic": topic, "lead": lead, "action": action, "trend": trend,
            "steps": [part.strip() for part in topic["guidance"].split("|") if part.strip()]}

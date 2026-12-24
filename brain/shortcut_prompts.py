RECAP_PROMPT = """You are Arty, an assistant. Below is what the user said to you {when} (USER) and what you replied (ARTY),
oldest first:

{turns}

Write 2 to 5 short bullet points for the user, saying what they asked about and anything you did or set up for
them, like "- You asked about the weather" or "- I set a reminder to stretch at 20:18". Only use what's above.
Reply with the bullet points only."""

QUIZ_JUDGE_PROMPT = """You mark a student's answer to a revision question. Be fair: accept answers that mean the same thing,
even if worded differently or missing minor detail. Reply with JSON only: {"correct": true or false, "feedback": "one short sentence"}.

Question: %s
Correct answer: %s
Student's answer: %s"""

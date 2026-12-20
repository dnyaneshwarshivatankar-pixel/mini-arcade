from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

GAMES = [
    {
        "id": "snake",
        "name": "Neon Snake",
        "icon": "🐍",
        "color": "#39ff88",
        "desc": "Eat the glowing orbs, grow longer and don't crash into yourself.",
        "howto": "Arrow keys / WASD or swipe to steer. Each orb is +10 points and the snake gets faster.",
    },
    {
        "id": "memory",
        "name": "Memory Match",
        "icon": "🧠",
        "color": "#19f3ff",
        "desc": "Flip the 3D cards and match all the pairs in as few moves as you can.",
        "howto": "Click cards to flip them. Fewer moves and less time means a higher score.",
    },
    {
        "id": "mole",
        "name": "Whack-a-Mole",
        "icon": "🔨",
        "color": "#ffe45e",
        "desc": "Moles pop out of the pits. Smash as many as you can in 30 seconds.",
        "howto": "Click or tap a mole when it pops up. Each hit is +10 points, and it speeds up over time.",
    },
]

# In-memory leaderboard (resets when the server restarts)
SCORES = {
    "snake": [{"name": "ACE", "score": 120}, {"name": "NEO", "score": 80}, {"name": "BOT", "score": 40}],
    "memory": [{"name": "ZED", "score": 820}, {"name": "MIA", "score": 640}, {"name": "BOB", "score": 410}],
    "mole": [{"name": "HAM", "score": 210}, {"name": "REX", "score": 150}, {"name": "JO", "score": 90}],
}


def top_scores(game):
    return sorted(SCORES[game], key=lambda s: s["score"], reverse=True)[:5]


@app.route("/")
def index():
    return render_template("index.html", games=GAMES)


@app.get("/api/scores/<game>")
def get_scores(game):
    if game not in SCORES:
        return jsonify(error="Unknown game"), 404
    return jsonify(scores=top_scores(game))


@app.post("/api/scores")
def post_score():
    data = request.get_json(silent=True) or {}
    game = data.get("game")
    if game not in SCORES:
        return jsonify(error="Unknown game"), 400

    try:
        score = int(data.get("score", 0))
    except (TypeError, ValueError):
        return jsonify(error="Invalid score"), 400
    if not 0 < score <= 100000:
        return jsonify(error="Score out of range"), 400

    name = str(data.get("name", "")).strip()[:12] or "PLAYER"
    SCORES[game].append({"name": name, "score": score})
    SCORES[game] = top_scores(game)
    return jsonify(scores=SCORES[game]), 201


if __name__ == "__main__":
    app.run(debug=True)
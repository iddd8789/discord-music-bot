Discord music bot (Marwan's music_bot.py, hosted for testing).

music_bot.py is his file, unmodified. start.py adds a token.txt bootstrap from
the DISCORD_TOKEN env var and a small HTTP endpoint (Render free web service
requires a bound port). /diag reports ffmpeg/yt-dlp status.

"""One of the two programs in test_two_programs.py. It gets ready, waits for a line of input, then posts."""
import sys

from breakroom import core

if __name__ == "__main__":
    home, name, count, thread = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    forum = core.Forum(home)
    print("ready", flush=True)
    sys.stdin.readline()
    for n in range(count):
        if thread == "new":
            forum.start("news-reporter", "sports", "question", "Same title", f"{name} {n} 🎈")
        else:
            forum.reply("news-reporter", thread, f"{name} {n} 🎈")

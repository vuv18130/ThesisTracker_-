"""Offline replay CLI; identical to evaluate.py and never calls an LLM."""
from evaluate import main
if __name__=="__main__":
    raise SystemExit(main())

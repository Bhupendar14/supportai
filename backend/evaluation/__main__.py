from evaluation.run import evaluate_system
import sys

if __name__ == "__main__":
    success = evaluate_system()
    sys.exit(0 if success else 1)

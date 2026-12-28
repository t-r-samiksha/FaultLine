"""What a person can do when a job stopped because of a permission, a limit or a service. A sandbox cannot repeat these, so nothing here was tested."""
from faultline.formats import Investigation

NOT_TESTED = "Not tested"
STEPS = {
    "denial": ["Ask the owner of {object} whether {account} should be able to read it",
               "If yes, the owner gives back only that right, and no more than before",
               "Run {job} again, and compare the number with the usual one"],
    "quota": ["Ask the owner of {object} how many calls {account} may make, and how many {job} needs",
              "Raise the limit to its earlier value, or let {job} make fewer calls",
              "Run {job} again after the limit has been raised or has started again"],
    "outage": ["Ask the owner of {object} whether it is running, and look at its own log",
               "Check that {account} calls the right address, if {object} was moved",
               "Run {job} again when {object} answers"],
    "code": ["Show the owner of {object} the error and the change that came before it",
             "Repair the program, or put its earlier version back, and test it with the input that failed",
             "Run {job} again, and compare the number with the usual one"],
}


def next_steps(run: Investigation) -> list[str]:
    error = run.detection.job_error
    if not error or not error.object or error.kind not in STEPS:
        return []
    words = {"object": error.object, "account": error.account or "the pipeline's account", "job": error.job}
    causes = [s for s in run.suspects if run.verdict and s.suspect_id in run.verdict.cause_ids]
    first = [f"Ask whoever made {s.change_ref} ({s.summary}) whether it can be taken back"
             + (f", from {s.after_ref} to {s.before_ref}" if s.before_ref and s.after_ref else "") for s in causes]
    return [f"{NOT_TESTED}: {text}" for text in first + [step.format(**words) for step in STEPS[error.kind]]]

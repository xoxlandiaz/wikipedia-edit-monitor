"""The supervised model wrapper, in its own module so that a pickled model refers to `analysis.classifier.Classifier`
whatever the entry point was (a class defined in a module run with `python -m` would be pickled as `__main__`)."""
from dataclasses import dataclass

from . import q2_design


@dataclass
class Classifier:
    """A supervised model on the Q2 design matrix. Higher score = review first."""
    design: q2_design.Design
    model: object

    def score(self, frame):
        return self.model.predict_proba(self.design.transform(frame))[:, 1]

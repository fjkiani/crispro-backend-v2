"""
Replication Stress Score (RSS) Service

Computes the RSS axis value for the 8D mechanism vector.

Published definition:
    Konstantinopoulos et al., Nature Communications 2021, PMID 34552099
    DOI: 10.1038/s41467-021-25904-w

RS-High = ≥1 genomic alteration in:
    RB pathway loss:      CCNE1 amp (>4 copies), RB1 loss, CDKN2A del, CDKN2B del
    Oncogene-induced RS:  MYC amp, MYCL1 amp, KRAS amp, ERBB2 amp, NF1 loss

RS-Low  = none of the above.

Encoding for vector axis:
    RS-High  → rss = 0.80
    RS-Low   → rss = 0.20
    No data  → rss = None  (never fabricate; axis excluded from scoring)

RUO: Research Use Only. Requires clinician review.
"""

from typing import Optional, List
from dataclasses import dataclass, field
import logging

logger = logging.getLogger(__name__)


@dataclass
class RSSResult:
    """Output of RSSService.compute_rss()."""

    rss: Optional[float]
    """Float in [0,1] for the rss vector axis, or None if no data."""

    rs_high: Optional[bool]
    """True = RS-High (gem alone sufficient). False = RS-Low (ATRi exploitable)."""

    confidence: str
    """'HIGH' (≥4 inputs provided) | 'LOW' | 'NONE'."""

    triggers: List[str] = field(default_factory=list)
    """Specific alterations that triggered RS-High, for provenance."""

    inputs_used: List[str] = field(default_factory=list)
    """Which NGS input fields were non-None."""


class RSSService:
    """
    Computes replication stress score from NGS alteration data.

    All inputs map directly to standard NGS panel outputs:
    copy number calls + pathogenic mutation calls.
    No RNA-seq required.
    """

    # CCNE1 amplification threshold (copies > 4 = amplified)
    CCNE1_AMP_THRESHOLD: float = 4.0

    # RSS axis encoding values
    RSS_HIGH_VALUE: float = 0.80
    RSS_LOW_VALUE: float = 0.20

    def compute_rss(
        self,
        # RB pathway loss alterations
        ccne1_copy_number: Optional[float] = None,
        rb1_loss: Optional[bool] = None,
        cdkn2a_deleted: Optional[bool] = None,
        cdkn2b_deleted: Optional[bool] = None,
        # Oncogene-induced replication stress alterations
        myc_amplified: Optional[bool] = None,
        mycl1_amplified: Optional[bool] = None,
        kras_amplified: Optional[bool] = None,
        erbb2_amplified: Optional[bool] = None,
        nf1_loss: Optional[bool] = None,
    ) -> RSSResult:
        """
        Compute RSS from available NGS alteration flags.

        Returns RSSResult with rss=None when no inputs are provided.
        Never fabricates a value from missing data.

        Args:
            ccne1_copy_number: CCNE1 copies from NGS; > 4 = amplified = RS-High
            rb1_loss:          RB1 del or loss-of-function mutation
            cdkn2a_deleted:    CDKN2A deletion
            cdkn2b_deleted:    CDKN2B deletion
            myc_amplified:     MYC amplification
            mycl1_amplified:   MYCL1 amplification
            kras_amplified:    KRAS amplification (copy number, not point mut)
            erbb2_amplified:   ERBB2/HER2 amplification
            nf1_loss:          NF1 loss-of-function or deletion
        """
        inputs_used: List[str] = []
        triggers: List[str] = []

        # Collect non-None inputs
        _input_map = {
            "ccne1_copy_number": ccne1_copy_number,
            "rb1_loss": rb1_loss,
            "cdkn2a_deleted": cdkn2a_deleted,
            "cdkn2b_deleted": cdkn2b_deleted,
            "myc_amplified": myc_amplified,
            "mycl1_amplified": mycl1_amplified,
            "kras_amplified": kras_amplified,
            "erbb2_amplified": erbb2_amplified,
            "nf1_loss": nf1_loss,
        }
        inputs_used = [k for k, v in _input_map.items() if v is not None]

        if not inputs_used:
            logger.debug("RSSService: no inputs — returning rss=None")
            return RSSResult(rss=None, rs_high=None, confidence="NONE")

        # ── Evaluate RS-High triggers (all based on PMID 34552099) ──────────────
        # RB pathway loss
        if ccne1_copy_number is not None and ccne1_copy_number > self.CCNE1_AMP_THRESHOLD:
            triggers.append(f"CCNE1_AMP(cn={ccne1_copy_number})")
        if rb1_loss:
            triggers.append("RB1_LOSS")
        if cdkn2a_deleted:
            triggers.append("CDKN2A_DEL")
        if cdkn2b_deleted:
            triggers.append("CDKN2B_DEL")

        # Oncogene-induced RS
        if myc_amplified:
            triggers.append("MYC_AMP")
        if mycl1_amplified:
            triggers.append("MYCL1_AMP")
        if kras_amplified:
            triggers.append("KRAS_AMP")
        if erbb2_amplified:
            triggers.append("ERBB2_AMP")
        if nf1_loss:
            triggers.append("NF1_LOSS")

        rs_high = len(triggers) > 0
        rss_value = self.RSS_HIGH_VALUE if rs_high else self.RSS_LOW_VALUE
        confidence = "HIGH" if len(inputs_used) >= 4 else "LOW"

        logger.info(
            "RSSService: rs_high=%s rss=%.2f triggers=%s confidence=%s inputs=%s",
            rs_high, rss_value, triggers, confidence, inputs_used,
        )

        return RSSResult(
            rss=rss_value,
            rs_high=rs_high,
            confidence=confidence,
            triggers=triggers,
            inputs_used=inputs_used,
        )


# Module-level singleton for import convenience
rss_service = RSSService()

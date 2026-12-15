import { useTranslation } from "react-i18next";
import type { S } from "./chart-model";

export function ComparisonSummary({value}: {value: S["ComparisonValue"]}) {
  const {t}=useTranslation();
  const description=value.basis_display
    ? t(value.mode==="predicted"?"d.predictedBasis":"d.personalBasis",{value:value.basis_display})
    : t(`d.${value.unavailable??"noComparison"}`);
  return <p className="comparison-summary">{description}</p>;
}

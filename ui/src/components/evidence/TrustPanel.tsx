import { Num, Table } from '@/components/ui/Table';
import { Term } from '@/components/ui/Tooltip';
import type { Coverage, Scorecard } from '@/lib/api-types';

const SET_LABELS: Record<string, string> = {
  research: 'Research questions',
  paragraphs: 'Paragraph questions',
  sentences: 'Sentence questions',
  human: 'Written by people',
};

/**
 * "How far this domain can be trusted": the benchmark scorecard and paper coverage. Domain-level information, so it
 * lives with the domain (opened from its header), not under every answer.
 */
export function TrustPanel({
  scorecard,
  coverage,
}: {
  scorecard: Scorecard | null | undefined;
  coverage: Coverage | null | undefined;
}) {
  const cov = coverage ?? scorecard?.coverage ?? null;
  return (
    <div className="dss-card__body">
      <p className="dss-note">
        {cov ? (
          <>
            <strong>
              {cov.ingested} of {cov.cited}
            </strong>{' '}
            papers cited by the review are in this domain.
          </>
        ) : (
          'The reference list has not been matched yet.'
        )}{' '}
        {scorecard
          ? 'Each question set below was answered by the service and judged against its reference answers.'
          : 'This domain has not been benchmarked yet.'}
      </p>
      {scorecard ? (
        <Table caption="Benchmark results by question set">
          <thead>
            <tr>
              <th>Question set</th>
              <th className="num">Questions</th>
              <th className="num">
                <Term definition="Share of questions whose answer a judge model found to agree with the reference answer; a question with no answer counts as zero.">
                  Agreement
                </Term>
              </th>
              <th className="num">
                <Term definition="How often the answer cited the paper the reference answer came from.">
                  Right paper
                </Term>
              </th>
              <th className="num">
                <Term definition="How often the answer cited the exact passage the reference answer came from.">
                  Right passage
                </Term>
              </th>
              <th>
                <Term definition="The best agreement this kind of question reached in the service's own tests, for comparison.">
                  Known ceiling
                </Term>
              </th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(scorecard.sets).map(([name, s]) => (
              <tr key={name}>
                <td>{SET_LABELS[name] ?? name}</td>
                <td className="num">{s.questions}</td>
                <td className="num">
                  <Num value={s.agreement_no_answer_as_zero} />
                </td>
                <td className="num">
                  <Num value={s.paper_recall} />
                </td>
                <td className="num">
                  <Num value={s.fact_passage_recall} />
                </td>
                <td className="dss-muted">{s.ceiling ?? ''}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      ) : null}
    </div>
  );
}

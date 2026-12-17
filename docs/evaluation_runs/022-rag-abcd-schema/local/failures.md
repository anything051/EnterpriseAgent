# 失败与拒答检查

| 题目 | 组 | 预期 | 实际 | 结果依据 |
| --- | --- | --- | --- | --- |
| db-checksum-expired | A | expired | insufficient_evidence | no_draft |
| db-checksum-expired | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| db-checksum-expired | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| db-checksum-expired | D | expired | insufficient_evidence | contradictory_evidence |
| db-retest-conflict | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| db-retest-conflict | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| db-retest-conflict | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| db-retest-conflict | D | conflict | insufficient_evidence | unsupported_claims |
| eval150-dev-answer-015 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-015 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-015 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-015 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-038 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-038 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-answer-038 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| eval150-dev-conflict-001 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-001 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-001 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-002 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-002 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-002 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-002 | D | conflict | insufficient_evidence | unsupported_claims |
| eval150-dev-conflict-003 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-003 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-003 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-004 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-004 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-004 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-004 | D | conflict | insufficient_evidence | incomplete_answer |
| eval150-dev-conflict-005 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-005 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-005 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-005 | D | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-006 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-006 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-006 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-007 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-007 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-007 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-007 | D | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-008 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-008 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-008 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-008 | D | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-009 | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-009 | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-conflict-009 | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-001 | A | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-001 | B | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-001 | C | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-002 | A | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-002 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-002 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-003 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-003 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-003 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-003 | D | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-004 | A | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-004 | B | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-004 | C | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-005 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-005 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-005 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-005 | D | expired | insufficient_evidence | incomplete_answer |
| eval150-dev-expired-006 | A | expired | insufficient_evidence | no_draft |
| eval150-dev-expired-006 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-006 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-007 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-007 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-007 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-007 | D | expired | insufficient_evidence | incomplete_answer |
| eval150-dev-expired-008 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-008 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-008 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-008 | D | expired | insufficient_evidence | incomplete_answer |
| eval150-dev-expired-009 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-009 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-009 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-009 | D | expired | insufficient_evidence | incomplete_answer |
| eval150-dev-expired-010 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-010 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-010 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-010 | D | expired | insufficient_evidence | contradictory_evidence |
| eval150-dev-expired-011 | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-011 | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-expired-011 | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-noanswer-015 | B | no_answer | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-noanswer-015 | C | no_answer | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| eval150-dev-noanswer-015 | D | no_answer | insufficient_evidence | incomplete_answer |
| eval150-dev-synthesis-001 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-001 | B | answer | insufficient_evidence | missing_citations |
| eval150-dev-synthesis-001 | C | answer | insufficient_evidence | missing_citations |
| eval150-dev-synthesis-001 | D | answer | insufficient_evidence | missing_citations |
| eval150-dev-synthesis-002 | A | answer | insufficient_evidence | missing_citations |
| eval150-dev-synthesis-002 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-002 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-002 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-003 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-003 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-003 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-003 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-004 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-004 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-004 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-004 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-005 | A | answer | insufficient_evidence | missing_citations |
| eval150-dev-synthesis-005 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-005 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-005 | D | answer | insufficient_evidence | unsupported_claims |
| eval150-dev-synthesis-006 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-006 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-006 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-006 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-007 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-007 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 3 |
| eval150-dev-synthesis-007 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 3 |
| eval150-dev-synthesis-007 | D | answer | insufficient_evidence | unsupported_claims |
| eval150-dev-synthesis-008 | A | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-008 | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-008 | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| eval150-dev-synthesis-008 | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 2 |
| neg-conflict | A | conflict | insufficient_evidence | no_draft |
| neg-conflict | B | conflict | insufficient_evidence | no_draft |
| neg-conflict | C | conflict | insufficient_evidence | no_draft |
| neg-expired | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| neg-expired | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| neg-expired | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| neg-part | A | partial | insufficient_evidence | missing_citations |
| neg-part | B | partial | insufficient_evidence | missing_citations |
| neg-part | C | partial | insufficient_evidence | missing_citations |
| neg-part | D | partial | insufficient_evidence | missing_citations |
| net-csv | B | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| net-csv | C | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| net-csv | D | answer | answered | 未通过事实规则或预期拒答，未匹配陈述 1 |
| net-retest-conflict | A | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| net-retest-conflict | B | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| net-retest-conflict | C | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| net-retest-conflict | D | conflict | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-backups-expired | A | expired | insufficient_evidence | no_draft |
| ops-backups-expired | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-backups-expired | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-backups-expired | D | expired | insufficient_evidence | contradictory_evidence |
| ops-image-expired | A | expired | insufficient_evidence | no_draft |
| ops-image-expired | B | expired | insufficient_evidence | no_draft |
| ops-image-expired | C | expired | insufficient_evidence | no_draft |
| ops-monitor-expired | A | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-monitor-expired | B | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-monitor-expired | C | expired | answered | 未通过事实规则或预期拒答，未匹配陈述 None |
| ops-monitor-expired | D | expired | insufficient_evidence | unsupported_claims |
| ops-partial-code | A | partial | insufficient_evidence | missing_citations |
| ops-partial-code | B | partial | insufficient_evidence | missing_citations |
| ops-partial-code | C | partial | insufficient_evidence | missing_citations |
| ops-partial-code | D | partial | insufficient_evidence | missing_citations |
| ops-past-deadline | D | answer | insufficient_evidence | contradictory_evidence |

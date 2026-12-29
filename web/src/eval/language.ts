import type { EvalCase } from '../types'

// Which questions the sidebar lists. English first: the demo is for
// North American interviewers; the Chinese questions stay one click away.
export type LangChoice = 'en' | 'zh' | 'all'

const CJK = /[\u4e00-\u9fff]/

// A question's language. Most recorded questions carry it; for the rest
// (lang: null) a single Chinese character means Chinese, as in the back end.
export function questionLang(item: EvalCase): 'en' | 'zh' {
  return item.lang ?? (CJK.test(item.question) ? 'zh' : 'en')
}

export function byLanguage(cases: EvalCase[], choice: LangChoice): EvalCase[] {
  return choice === 'all' ? cases : cases.filter((item) => questionLang(item) === choice)
}

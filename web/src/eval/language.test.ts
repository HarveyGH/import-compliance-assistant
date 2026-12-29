import { describe, expect, it } from 'vitest'
import { fakeCase } from '../test/fakeCases'
import { byLanguage, questionLang } from './language'

describe('question language', () => {
  const en = fakeCase({ id: 'e', question: 'What is BMS?', lang: 'en' })
  const zh = fakeCase({ id: 'z', question: '什么是 BMS？', lang: 'zh' })
  const unknownZh = fakeCase({ id: 'u1', question: '我的订单', lang: null })
  const unknownEn = fakeCase({ id: 'u2', question: 'my orders', lang: null })

  it('uses the recorded language, or guesses it from the text', () => {
    expect(questionLang(en)).toBe('en')
    expect(questionLang(unknownZh)).toBe('zh')
    expect(questionLang(unknownEn)).toBe('en')
  })

  it('keeps only the chosen language, or everything', () => {
    const all = [en, zh, unknownZh, unknownEn]
    expect(byLanguage(all, 'en').map((c) => c.id)).toEqual(['e', 'u2'])
    expect(byLanguage(all, 'zh').map((c) => c.id)).toEqual(['z', 'u1'])
    expect(byLanguage(all, 'all')).toHaveLength(4)
  })
})

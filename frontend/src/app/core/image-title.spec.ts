import { formatImageUploadDate, shortImageTitle } from './image-title';

describe('shortImageTitle', () => {
  it('keeps a 角色三與角色四 scene name and only moves the date out of the heading', () => {
    expect(
      shortImageTitle(
        '角色三與角色四每日圖文 2026-12-20（一）日月潭之一',
        '清晨湖面飄著薄霧，角色三牽著角色四搭纜車看山水，剝好熱呼呼的茶葉蛋先餵她一口，又在文武廟前揮手拍照',
      ),
    ).toBe('角色三與角色四每日圖文（一）日月潭之一');
  });

  it('strips a truncated 角色一 caption prefix from the stored title', () => {
    expect(
      shortImageTitle(
        '角色一每日圖文 2026-12-12（二）黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信',
        '黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信標仍亮著微光',
      ),
    ).toBe('角色一每日圖文（二）');
  });

  it('strips a truncated 角色二 caption prefix from the stored title', () => {
    expect(
      shortImageTitle(
        '角色二每日圖文 2026-12-12（一）黃區空城的屋頂上，角色二趴伏著架好槍，瞄準鏡裡是淨',
        '黃區空城的屋頂上，角色二趴伏著架好槍，瞄準鏡裡是淨化塔信標旁徘徊的鐵血單位',
      ),
    ).toBe('角色二每日圖文（一）');
  });

  it('strips a full caption that was copied into the title', () => {
    expect(
      shortImageTitle(
        '角色三與角色四每日圖文 2026-12-25（一）大湖草莓園之行開採後出貨的草莓，會用紙盒分裝、結上紅色緞帶出售',
        '大湖草莓園之行開採後出貨的草莓，會用紙盒分裝、結上紅色緞帶出售',
      ),
    ).toBe('角色三與角色四每日圖文（一）');
  });

  it('keeps a 角色五 short scene name that is not a caption prefix', () => {
    expect(shortImageTitle('角色五每日圖文 2026-12-25（一）一起拆禮物', '角色五與角色六：一起拆禮物')).toBe(
      '角色五每日圖文（一）一起拆禮物',
    );
  });

  it('keeps a standalone title that does not embed a date', () => {
    expect(shortImageTitle('角色五與角色六一起追劇', '蓋著同一條小毯子追劇')).toBe('角色五與角色六一起追劇');
  });
});

describe('formatImageUploadDate', () => {
  it('formats the catalog createdAt day in Taipei time', () => {
    expect(formatImageUploadDate('2026-12-25T00:00:00+08:00')).toBe('2026/12/25');
  });
});

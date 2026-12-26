import { formatImageUploadDate, shortImageTitle } from './image-title';

describe('shortImageTitle', () => {
  it('keeps a 蛋黃與噗噗 scene name and only moves the date out of the heading', () => {
    expect(
      shortImageTitle(
        '蛋黃與噗噗每日圖文 2026-12-20（一）日月潭之一',
        '清晨湖面飄著薄霧，蛋黃牽著噗噗搭纜車看山水，剝好熱呼呼的茶葉蛋先餵她一口，又在文武廟前揮手拍照',
      ),
    ).toBe('蛋黃與噗噗每日圖文（一）日月潭之一');
  });

  it('strips a truncated 海倫 caption prefix from the stored title', () => {
    expect(
      shortImageTitle(
        '海倫每日圖文 2026-12-12（二）黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信',
        '黃區的風捲著沙塵掠過被遺棄的城鎮，遠處淨化塔的信標仍亮著微光',
      ),
    ).toBe('海倫每日圖文（二）');
  });

  it('strips a truncated 秋樺 caption prefix from the stored title', () => {
    expect(
      shortImageTitle(
        '秋樺每日圖文 2026-12-12（一）黃區空城的屋頂上，秋樺趴伏著架好槍，瞄準鏡裡是淨',
        '黃區空城的屋頂上，秋樺趴伏著架好槍，瞄準鏡裡是淨化塔信標旁徘徊的鐵血單位',
      ),
    ).toBe('秋樺每日圖文（一）');
  });

  it('strips a full caption that was copied into the title', () => {
    expect(
      shortImageTitle(
        '蛋黃與噗噗每日圖文 2026-12-25（一）大湖草莓園之行開採後出貨的草莓，會用紙盒分裝、結上紅色緞帶出售',
        '大湖草莓園之行開採後出貨的草莓，會用紙盒分裝、結上紅色緞帶出售',
      ),
    ).toBe('蛋黃與噗噗每日圖文（一）');
  });

  it('keeps a 布布 short scene name that is not a caption prefix', () => {
    expect(shortImageTitle('布布每日圖文 2026-12-25（一）一起拆禮物', '布布與一二：一起拆禮物')).toBe(
      '布布每日圖文（一）一起拆禮物',
    );
  });

  it('keeps a standalone title that does not embed a date', () => {
    expect(shortImageTitle('布布與一二一起追劇', '蓋著同一條小毯子追劇')).toBe('布布與一二一起追劇');
  });
});

describe('formatImageUploadDate', () => {
  it('formats the catalog createdAt day in Taipei time', () => {
    expect(formatImageUploadDate('2026-12-25T00:00:00+08:00')).toBe('2026/12/25');
  });
});

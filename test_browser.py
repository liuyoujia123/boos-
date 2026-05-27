"""极简测试：分别试百度、BOSS直聘，用Chromium和Firefox"""
import asyncio
from playwright.async_api import async_playwright


async def test_browser(browser_type: str, url: str):
    print(f"\n--- {browser_type} → {url} ---")
    pw = await async_playwright().start()

    if browser_type == "chromium":
        browser = await pw.chromium.launch(headless=False)
    else:
        browser = await pw.firefox.launch(headless=False)

    context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page = await context.new_page()

    try:
        await page.goto(url, wait_until="load", timeout=30000)
        await asyncio.sleep(5)
        print(f"5秒后URL: {page.url[:80]}")
    except Exception as e:
        print(f"失败: {e}")

    await browser.close()
    await pw.stop()


async def main():
    # 先试百度（排除网站本身的问题）
    await test_browser("chromium", "https://www.baidu.com")
    # 再试BOSS
    await test_browser("chromium", "https://www.zhipin.com")
    # 用Firefox试BOSS
    await test_browser("firefox", "https://www.zhipin.com")

asyncio.run(main())

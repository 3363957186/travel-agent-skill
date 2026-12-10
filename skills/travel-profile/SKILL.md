---
name: travel-profile
description: 中文旅行规划·旅行档案。建、加、改本人和同行人的旅行档案（硬约束、体力节奏、偏好与否决），其他旅行技能都按这份档案做判断。第一次用旅行规划技能（工作区没有 travel-profile/self.md 或带 UNFILLED）、加一个新的同行人、或用户说"更新一下我的档案""我其实不喜欢 X"时使用。
---

# 旅行档案

档案是其他旅行技能（where-to-go、trip-guide、trip-review、trip-retro）做判断的依据。档案放工作区的 `travel-profile/`，不放技能目录。

`<工具目录>` 指本技能目录旁边的 `travel-tools`（`<技能目录>/../travel-tools`）。

## 有没有档案

`travel-profile/self.md` 不存在或带 `<!-- UNFILLED -->` → 先按 `references/onboarding.md` 建档（12 题，每题带"不知道"），再开工。骨架用本目录的 `profiles/self.example.md`。

## 三件事，各读一处

| 要做什么 | 读 |
|---|---|
| 第一次建本人档案 | `references/onboarding.md` |
| 加一个同行人 | `references/onboarding.md`「加同行人：只要 6 题」，骨架 `profiles/people/_template.md`，写到 `travel-profile/people/<名字>.md` |
| 改已有档案（用户纠正、游记里发现新东西） | `references/profile-interview.md`：蒸馏 → 单选 → diff |

开工前确认档案里可疑的条目：

```bash
python3 <工具目录>/scripts/profile.py review <工作区>/travel-profile [--people 名字1,名字2] [--months 3]
python3 <工具目录>/scripts/profile.py confirm <档案文件> R1 R2 … --how "本人确认"|"本人转述"
```

## 禁止

- 不在用户没确认的情况下改档案：先给 diff，选择题确认。不替同行人假设偏好。
- 不移动、归档、重命名或删除 `travel-profile/` 里已有的文件；要整理先列出来问用户。

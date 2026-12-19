---
title: Windows co-installers, sneaky bloatware, and local privilege escalation
date: '2021-09-02T10:57:06-04:00'
lastmod: '2021-09-22T21:52:53-04:00'
slug: windows-co-installers-sneaky-bloatware-local-privilege-escalation
url: /2021/09/windows-co-installers-sneaky-bloatware-local-privilege-escalation/
author: Adam Barnett
description: Happily, there is a better way. It is possible to tell Windows 10 that actually, no, you don’t want stuff automatically running and installing just because you’ve plugged in a mouse.
categories:
- Technology
- Windows
leaf_categories:
- Technology
- Windows
tags:
- Privilege Escalation
image: /wp-content/uploads/2021/09/mouse-windows.png
image_caption: Mickey Mouse local privilege escalation
wp_id: 556
---

On 2021-08-21, security researcher @j0nh4t highlighted a local privilege escalation technique for Windows 10 which is about as simple as it gets. Plug in a Razer mouse, get an elevated PowerShell:

<figure class="embed tweet"><blockquote><p dir="ltr" lang="en">Need local admin and have physical access?<br/>– Plug a Razer mouse (or the dongle)<br/>– Windows Update will download and execute RazerInstaller as SYSTEM<br/>– Abuse elevated Explorer to open Powershell with Shift+Right click<br/><br/>Tried contacting <a href="https://twitter.com/Razer?ref_src=twsrc%5Etfw">@Razer</a>, but no answers. So here's a freebie <a href="https://t.co/xDkl87RCmz">pic.twitter.com/xDkl87RCmz</a></p>— jonhat (@j0nh4t) <a href="https://twitter.com/j0nh4t/status/1429049506021138437?ref_src=twsrc%5Etfw">August 21, 2021</a></blockquote></figure>

Lots of people have noted that this isn’t limited to Razer by any means, nor is it limited to mice. I own one Razer device – a Razer Kiyo webcam – and it is also vulnerable, because Razer decided to let the user select where the software should be installed using a UI with SYSTEM privileges. Nice.

Various other people have pointed out, not without cause, that this isn’t just a Razer problem. Razer should have listened to @j0nh4t, but this LPE, which requires almost no skill or knowledge to use, wouldn’t have been possible without Microsoft’s free and easy approach to installing stuff so it just works (PrintNightmare, anyone?)

## Windows, could you please just not do this?

[Still more people](https://www.forbes.com/sites/daveywinder/2021/08/28/new-windows-10-hacking-warning-for-millions-of-users/) have suggested that the only mitigation available looks like this:

1. **Keeping all your drivers up to date**. Good call, but I don’t want to install the Razer bloatware and I never will, so it’s going to prompt me every time even if the drivers are up to date.
2. **Controlling who has physical access to your machine.** If someone’s in my house accessing my computer without my consent, I have a bigger issue anyway.
3. **Err, that’s it.** Really? No config switch to prevent Windows rolling out the red carpet and insisting we install bloatware with wide-open vulnerabilities?

Happily, there *is* a better way. Will Dormann, Vulnerability Analyst at the CERT/CC, points out that it is possible to tell Windows 10 that actually, no, you don’t want stuff automatically running and installing just because you’ve plugged in a mouse:

<figure class="embed tweet"><blockquote><p dir="ltr" lang="en">Do you not like the fact that connecting a Razer device auto-runs an arbitrary installer w/ privs?<br/>Do you suspect that other devices may be exploitable?<br/>Fear not!  <br/>Set HKLMSOFTWAREMicrosoftWindowsCurrentVersionDevice InstallerDisableCoInstallers = 1<a href="https://t.co/iMQ1MTO4vw">https://t.co/iMQ1MTO4vw</a> <a href="https://t.co/qQM4URQEqf">https://t.co/qQM4URQEqf</a> <a href="https://t.co/Zi4VRv49TG">pic.twitter.com/Zi4VRv49TG</a></p>— Will Dormann (@wdormann) <a href="https://twitter.com/wdormann/status/1432703702079508480?ref_src=twsrc%5Etfw">August 31, 2021</a></blockquote></figure>

I tested it. Works for me. Here’s the .reg:

```javascript
Windows Registry Editor Version 5.00

[HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows\CurrentVersion\Device Installer]
"DisableCoInstallers"=dword:00000001
```

## Learning how to learn

When another Twitter user asked, Will Dormann was also kind enough to explain how he discovered this one simple trick to stop Windows from being so annoying while simultaneously making it so easy to compromise a machine:

<figure class="embed tweet"><blockquote><p dir="ltr" lang="en">Sure thing.  I didn't actually get the advice from anywhere.  But rather, I had Process Monitor open while a new USB device triggered a driver install.<br/>DrvInst.exe became a process of interest.<br/>And one of the first things it looks for is DisableCoInstallers.<br/>Set it and re-test!</p>— Will Dormann (@wdormann) <a href="https://twitter.com/wdormann/status/1432722062355873799?ref_src=twsrc%5Etfw">August 31, 2021</a></blockquote></figure>

## Freedom, security, and convenience

Are there downsides to preventing automatic installation/running of whatever software has made it through the clearly lax Microsoft and vendor review processes? Sure, you will sacrifice some convenience here:

<figure class="pullquote"><blockquote><p>It is important to note that making this change will block a device’s configuration software from automatically being installed. Instead, you will need to download and install it from the vendor’s site manually.</p><cite><a href="https://www.bleepingcomputer.com/news/microsoft/how-to-block-windows-plug-and-play-auto-installing-insecure-apps/">Lawrence Abrams, BleepingComputer</a></cite></blockquote></figure>

I’m very much OK with that. Perhaps you are too.

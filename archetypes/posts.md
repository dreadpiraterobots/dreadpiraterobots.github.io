---
title: "{{ replace .File.ContentBaseName "-" " " | title }}"
date: {{ .Date }}
url: /{{ now.Format "2006/01" }}/{{ .File.ContentBaseName }}/
description: ""
categories: []
leaf_categories: []
tags: []
draft: true
---


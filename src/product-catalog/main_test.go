// Copyright The OpenTelemetry Authors
// SPDX-License-Identifier: Apache-2.0
package main

import (
	"context"
	"testing"

	"github.com/XSAM/otelsql"
)

func TestParseDBStatement(t *testing.T) {
	tests := []struct {
		name           string
		method         otelsql.Method
		query          string
		wantOperation  string
		wantCollection string
	}{
		{
			name:   "list products",
			method: otelsql.MethodConnQuery,
			query: `
		SELECT p.id, p.name, p.description, p.picture,
		       p.price_currency_code, p.price_units, p.price_nanos, p.categories
		FROM catalog.products p
		ORDER BY p.id
	`,
			wantOperation:  "SELECT",
			wantCollection: "catalog.products",
		},
		{
			name:           "search products",
			method:         otelsql.MethodConnQuery,
			query:          "SELECT p.id FROM catalog.products p WHERE LOWER(p.name) LIKE $1 OR LOWER(p.description) LIKE $1 ORDER BY p.id",
			wantOperation:  "SELECT",
			wantCollection: "catalog.products",
		},
		{
			name:           "get product",
			method:         otelsql.MethodConnQuery,
			query:          "select p.id from catalog.products p where p.id = $1",
			wantOperation:  "SELECT",
			wantCollection: "catalog.products",
		},
		{
			name:           "lock table",
			method:         otelsql.MethodConnExec,
			query:          "LOCK TABLE catalog.products IN ACCESS EXCLUSIVE MODE",
			wantOperation:  "LOCK",
			wantCollection: "catalog.products",
		},
		{
			name:           "insert",
			method:         otelsql.MethodStmtExec,
			query:          `INSERT INTO "catalog"."products" (id) VALUES ($1)`,
			wantOperation:  "INSERT",
			wantCollection: `"catalog"."products"`,
		},
		{
			name:           "update",
			method:         otelsql.MethodConnExec,
			query:          "UPDATE catalog.products SET name = $1 WHERE id = $2",
			wantOperation:  "UPDATE",
			wantCollection: "catalog.products",
		},
		{
			name:           "statement without a table",
			method:         otelsql.MethodConnQuery,
			query:          "SELECT 1",
			wantOperation:  "SELECT",
			wantCollection: "",
		},
		{name: "empty statement", method: otelsql.MethodConnQuery},
		{name: "begin", method: otelsql.MethodConnBeginTx},
		{name: "rollback", method: otelsql.MethodTxRollback},
		{name: "commit", method: otelsql.MethodTxCommit},
		{name: "ping", method: otelsql.MethodConnPing},
		{
			name:   "prepare keeps the method name",
			method: otelsql.MethodConnPrepare,
			query:  "SELECT p.id FROM catalog.products p",
		},
		{
			// Known limitation: the first FROM in the text is taken as the table,
			// so a FROM inside a function call is mistaken for it.
			name:           "extract with from is a false positive",
			method:         otelsql.MethodConnQuery,
			query:          "SELECT EXTRACT(year FROM p.created_at) FROM catalog.products p",
			wantOperation:  "SELECT",
			wantCollection: "p.created_at",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			operation, collection := parseDBStatement(tt.method, tt.query)
			if operation != tt.wantOperation || collection != tt.wantCollection {
				t.Errorf("parseDBStatement(%q, %q) = (%q, %q), want (%q, %q)",
					tt.method, tt.query, operation, collection, tt.wantOperation, tt.wantCollection)
			}
		})
	}
}

func TestDBSpanName(t *testing.T) {
	tests := []struct {
		method otelsql.Method
		query  string
		want   string
	}{
		{otelsql.MethodConnQuery, "SELECT p.id FROM catalog.products p", "SELECT catalog.products"},
		{otelsql.MethodConnExec, "LOCK TABLE catalog.products IN ACCESS EXCLUSIVE MODE", "LOCK catalog.products"},
		{otelsql.MethodConnQuery, "SELECT 1", "SELECT"},
		{otelsql.MethodConnBeginTx, "", "sql.conn.begin_tx"},
		{otelsql.MethodTxRollback, "", "sql.tx.rollback"},
		{otelsql.MethodConnQuery, "", "sql.conn.query"},
	}

	for _, tt := range tests {
		if got := dbSpanName(context.Background(), tt.method, tt.query); got != tt.want {
			t.Errorf("dbSpanName(%q, %q) = %q, want %q", tt.method, tt.query, got, tt.want)
		}
	}
}

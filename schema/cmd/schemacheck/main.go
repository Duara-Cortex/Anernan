// Command schemacheck runs the Go schema parity check on a directory.
package main

import (
	"fmt"
	"os"

	"github.com/rasJacobCharles/Anernan/schema"
)

func main() {
	if len(os.Args) > 2 {
		fmt.Fprintln(os.Stderr, "usage: schemacheck [dir]")
		os.Exit(1)
	}

	dir := "schema"
	if len(os.Args) == 2 {
		dir = os.Args[1]
	}

	if err := schema.Check(dir); err != nil {
		fmt.Fprintf(os.Stderr, "schemacheck: %v\n", err)
		os.Exit(1)
	}

	fmt.Printf("schemacheck: %s is empty (0 schemas)\n", dir)
}
